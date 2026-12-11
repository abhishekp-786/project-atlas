/**
 * Shared local Node HTTP API middleware used by both `vite dev` and `apps/dashboard/server.js`.
 * Serves:
 *   GET  /api/scenarios           -> public + candidate scenario JSONs
 *   GET  /api/config              -> candidate/atlas.config.json (JS vs Python/external language)
 *   POST /api/run-controller      -> executes configured candidate controller (any language!) and returns frames/logs
 *   GET  /api/progress            -> verified level progression & saved local pass results
 *   GET  /api/baseline            -> saved Level 1 baseline metrics (if any)
 *   GET  /api/logs                -> recent execution logs summary
 *   GET  /api/black-box           -> read candidate/black-box/data.json (Level 2 persistence helper)
 *   POST /api/black-box           -> write candidate/black-box/data.json (Level 2 persistence helper)
 */

import fs from 'node:fs';
import path from 'node:path';
import { REPO_ROOT, listScenarios } from '../../cli/scenarios.js';
import { loadCandidateConfig, executeCandidateController } from '../../cli/runner.js';
import { getProgressState } from '../../assessment/progress.js';

const BLACK_BOX_DATA = path.join(REPO_ROOT, 'candidate', 'black-box', 'data.json');
const BASELINE_FILE = path.join(REPO_ROOT, 'candidate', 'experiments', 'baseline_metrics.json');
const LOGS_DIR = path.join(REPO_ROOT, 'logs');

function sendJson(res, status, payload) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.end(JSON.stringify(payload));
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
      if (raw.length > 2 * 1024 * 1024) reject(new Error('Payload too large'));
    });
    req.on('end', () => resolve(raw));
    req.on('error', reject);
  });
}

export function createAtlasApiMiddleware() {
  return async function atlasApi(req, res, next) {
    const url = (req.url || '').split('?')[0];
    if (!url.startsWith('/api/')) return next();

    try {
      if (url === '/api/scenarios' && req.method === 'GET') {
        const list = listScenarios(REPO_ROOT).map((s) => ({
          id: s.id,
          name: s.name,
          level: s.level,
          source: s.source,
          scenario: s.scenario,
        }));
        return sendJson(res, 200, { ok: true, scenarios: list });
      }

      if (url === '/api/config' && req.method === 'GET') {
        return sendJson(res, 200, { ok: true, config: loadCandidateConfig(REPO_ROOT) });
      }

      if (url === '/api/run-controller' && req.method === 'POST') {
        const body = JSON.parse((await readBody(req)) || '{}');
        const scenario = body.scenario;
        const seed = Number.isFinite(Number(body.seed)) ? Number(body.seed) : 42;
        if (!scenario || typeof scenario !== 'object') {
          return sendJson(res, 400, { ok: false, error: 'Missing scenario object in request body.' });
        }
        const result = await executeCandidateController({
          scenario,
          seed,
          repoRoot: REPO_ROOT,
        });
        return sendJson(res, 200, { ok: true, result });
      }

      if (url === '/api/progress' && req.method === 'GET') {
        return sendJson(res, 200, { ok: true, progress: getProgressState(REPO_ROOT) });
      }

      if (url === '/api/baseline' && req.method === 'GET') {
        if (!fs.existsSync(BASELINE_FILE)) {
          return sendJson(res, 200, { ok: true, baseline: null });
        }
        const data = JSON.parse(fs.readFileSync(BASELINE_FILE, 'utf8'));
        return sendJson(res, 200, { ok: true, baseline: data });
      }

      if (url === '/api/logs' && req.method === 'GET') {
        if (!fs.existsSync(LOGS_DIR)) return sendJson(res, 200, { ok: true, logs: [] });
        const files = fs.readdirSync(LOGS_DIR)
          .filter((f) => f.endsWith('.json'))
          .sort()
          .reverse()
          .slice(0, 15);
        const logs = files.map((f) => {
          try {
            const parsed = JSON.parse(fs.readFileSync(path.join(LOGS_DIR, f), 'utf8'));
            return {
              file: f,
              timestamp: parsed.timestamp,
              scenarioId: parsed.scenarioId || (parsed.scenarios || []).join(','),
              success: parsed.missionStatus ? parsed.missionStatus.success : parsed.aggregate?.successRate === 1,
              simTime: parsed.missionStatus?.metrics?.simTime ?? parsed.aggregate?.avgSimTime ?? null,
            };
          } catch {
            return { file: f, error: 'unreadable' };
          }
        });
        return sendJson(res, 200, { ok: true, logs });
      }

      if (url === '/api/black-box' && req.method === 'GET') {
        if (!fs.existsSync(BLACK_BOX_DATA)) {
          const handoverPath = path.join(REPO_ROOT, 'candidate', 'black-box', 'handover.json');
          if (!fs.existsSync(handoverPath)) {
            return sendJson(res, 200, { ok: true, data: null });
          }
          const data = JSON.parse(fs.readFileSync(handoverPath, 'utf8'));
          return sendJson(res, 200, { ok: true, data });
        }
        const data = JSON.parse(fs.readFileSync(BLACK_BOX_DATA, 'utf8'));
        return sendJson(res, 200, { ok: true, data });
      }

      if (url === '/api/black-box' && req.method === 'POST') {
        const body = await readBody(req);
        const parsed = JSON.parse(body || '{}');
        fs.mkdirSync(path.dirname(BLACK_BOX_DATA), { recursive: true });
        fs.writeFileSync(BLACK_BOX_DATA, JSON.stringify(parsed, null, 2), 'utf8');
        return sendJson(res, 200, { ok: true, saved: true });
      }

      return sendJson(res, 404, { ok: false, error: `Unknown API route: ${url}` });
    } catch (err) {
      return sendJson(res, 500, { ok: false, error: err.message });
    }
  };
}
