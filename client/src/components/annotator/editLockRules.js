/** Rules of the annotator's edit lock that can be checked without a page. */

export const HEARTBEAT_MS = 60 * 1000;

/**
 * Whether the page should renew its edit lock now: it holds the lock, is
 * not paused (idle, hidden), a minute has passed since the last renewal and
 * there has been input since then.
 */
export function heartbeatDue({ now, lastBeat, lastInput, paused, holding }) {
  if (!holding || paused) return false;
  if (now - lastBeat < HEARTBEAT_MS) return false;
  return lastInput > lastBeat;
}
