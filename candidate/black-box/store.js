import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const handoverPath = path.join(__dirname, 'handover.json');

export const BLACK_BOX_STATUS = Object.freeze({
  implemented: true,
  persistence: 'disk',
  format: 'json',
});

function readHandover() {
  try {
    if (!fs.existsSync(handoverPath)) {
      return { ok: false, message: 'handover.json is missing.' };
    }
    const handover = JSON.parse(fs.readFileSync(handoverPath, 'utf8'));
    if (!handover || typeof handover !== 'object') {
      return { ok: false, message: 'handover.json is not a valid object.' };
    }
    return { ok: true, handover };
  } catch (error) {
    return { ok: false, message: `Unable to read handover.json: ${error.message}` };
  }
}

export async function saveEntry(entry) {
  const result = readHandover();
  if (!result.ok) return result;
  if (!entry || typeof entry !== 'object') {
    return { ok: false, message: 'Entry must be a JSON object.' };
  }
  const entryId = String(entry.id || `HB-${Date.now()}`).trim();
  const storedEntry = { ...entry, id: entryId };
  const handover = result.handover;
  handover.runtimeEntries = Array.isArray(handover.runtimeEntries)
    ? [...handover.runtimeEntries, storedEntry]
    : [storedEntry];
  try {
    fs.writeFileSync(handoverPath, JSON.stringify(handover, null, 2), 'utf8');
    return { ok: true, entry: storedEntry };
  } catch (error) {
    return { ok: false, message: `Unable to persist handover.json: ${error.message}` };
  }
}

export async function listEntries() {
  const result = readHandover();
  if (!result.ok) return { ok: false, entries: [], message: result.message };

  const entries = [
    ...(result.handover.verifiedFacts || []).map((entry) => ({ category: 'verified', ...entry })),
    ...(result.handover.outdatedOrFalseClaims || []).map((entry) => ({ category: 'outdated_or_false', ...entry })),
    ...(result.handover.workcellChanges || []).map((entry) => ({ category: 'workcell_change', ...entry })),
    ...(result.handover.runtimeEntries || []).map((entry) => ({ category: 'runtime', ...entry })),
  ];
  return { ok: true, entries };
}

export async function queryEntries(query = {}) {
  const result = await listEntries();
  if (!result.ok) return result;
  const terms = [query.id, query.text, query.problem, query.scenario]
    .filter((value) => typeof value === 'string')
    .map((value) => value.toLowerCase().trim())
    .filter(Boolean);
  if (terms.length === 0) return result;
  const entries = result.entries.filter((entry) => {
    const haystack = JSON.stringify(entry).toLowerCase();
    return terms.some((term) => haystack.includes(term));
  });
  return { ok: true, entries };
}

export async function exportHandover() {
  const result = readHandover();
  if (!result.ok) return { ok: false, handover: null, message: result.message };
  return { ok: true, handover: result.handover };
}
