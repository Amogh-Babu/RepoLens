/**
 * Explicit consent tracking before sending repository data to an AI provider.
 *
 * Confirming once remembers consent for the current analysis in this browser
 * tab (sessionStorage + in-memory fallback), so stepping through a reading
 * tour does not re-prompt on every file. Checking "Don't ask again" persists
 * consent across sessions in localStorage.
 */

const PERSISTENT_KEY = 'repolens.ai.consent.dontAskAgain';
const SESSION_PREFIX = 'repolens.ai.consent.session.';

const sessionConsented = new Set<string>();

export function hasAiConsent(analysisId: string): boolean {
  if (sessionConsented.has(analysisId)) return true;
  try {
    if (globalThis.localStorage?.getItem(PERSISTENT_KEY) === '1') return true;
  } catch {
    // Ignore storage errors (private browsing, blocked storage).
  }
  try {
    if (
      globalThis.sessionStorage?.getItem(SESSION_PREFIX + analysisId) === '1'
    ) {
      sessionConsented.add(analysisId);
      return true;
    }
  } catch {
    // Ignore storage errors.
  }
  return false;
}

export function grantAiConsent(
  analysisId: string,
  dontAskAgain: boolean,
): void {
  sessionConsented.add(analysisId);
  try {
    globalThis.sessionStorage?.setItem(SESSION_PREFIX + analysisId, '1');
  } catch {
    // Fallback to in-memory set only.
  }
  if (dontAskAgain) {
    try {
      globalThis.localStorage?.setItem(PERSISTENT_KEY, '1');
    } catch {
      // Ignore storage errors.
    }
  }
}

export function clearAiConsent(): void {
  sessionConsented.clear();
  try {
    globalThis.localStorage?.removeItem(PERSISTENT_KEY);
  } catch {
    // Nothing to clear.
  }
  try {
    const storage = globalThis.sessionStorage;
    if (storage !== undefined) {
      for (let i = storage.length - 1; i >= 0; i -= 1) {
        const key = storage.key(i);
        if (key !== null && key.startsWith(SESSION_PREFIX)) {
          storage.removeItem(key);
        }
      }
    }
  } catch {
    // Nothing to clear.
  }
}
