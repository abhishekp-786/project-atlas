export const BLACK_BOX_STATUS = Object.freeze({
  implemented: true,
  persistence: 'disk',
  format: 'json',
});

async function readHandover() {
  if (typeof window !== 'undefined' && typeof fetch === 'function') {
    try {
      const response = await fetch('/api/black-box');
      const result = await response.json();
      if (response.ok && result.ok) {
        if (result.data) return { ok: true, handover: result.data };
        return { ok: false, message: 'Black Box data is unavailable.' };
      }
      return { ok: false, message: result.error || 'Unable to load the Black Box.' };
    } catch (error) {
      return { ok: false, message: `Unable to load the Black Box: ${error.message}` };
    }
  }

  try {
    const fs = await import('node:fs');
    const path = await import('node:path');
    const { fileURLToPath } = await import('node:url');
    const __dirname = path.dirname(fileURLToPath(import.meta.url));
    const handoverPath = path.join(__dirname, 'handover.json');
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
  const result = await readHandover();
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

  if (typeof window !== 'undefined' && typeof fetch === 'function') {
    try {
      const response = await fetch('/api/black-box', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(handover),
      });
      const result = await response.json();
      if (!response.ok || !result.ok) {
        return { ok: false, message: result.error || 'Unable to persist the handover.' };
      }
      return { ok: true, entry: storedEntry };
    } catch (error) {
      return { ok: false, message: `Unable to persist the handover: ${error.message}` };
    }
  }

  try {
    const fs = await import('node:fs');
    const path = await import('node:path');
    const { fileURLToPath } = await import('node:url');
    const __dirname = path.dirname(fileURLToPath(import.meta.url));
    const handoverPath = path.join(__dirname, 'handover.json');
    fs.writeFileSync(handoverPath, JSON.stringify(handover, null, 2), 'utf8');
    return { ok: true, entry: storedEntry };
  } catch (error) {
    return { ok: false, message: `Unable to persist handover.json: ${error.message}` };
  }
}

export async function listEntries() {
  const result = await readHandover();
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
  const result = await readHandover();
  if (!result.ok) return { ok: false, handover: null, message: result.message };
  return { ok: true, handover: result.handover };
}
