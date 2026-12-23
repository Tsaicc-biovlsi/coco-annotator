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

export const IDLE_MS = 3 * 60 * 1000;

/**
 * What the page does about its clock and its edit lock, looked at every few
 * seconds and when the tab is hidden:
 *   "stop"       no input for the idle time: the time stops, the lock goes
 *   "stop-keep"  the tab was hidden: the time stops, the lock stays for now
 *   "release"    hidden with the lock kept, and now idle for the idle time
 *   null         nothing (working, or already stopped)
 */
export function idleStep({ hidden, quietMs, paused, lockKept }) {
  const idle = quietMs > IDLE_MS;
  if (!paused) {
    if (idle) return "stop";
    return hidden ? "stop-keep" : null;
  }
  return lockKept && idle ? "release" : null;
}

/**
 * A save the server refused because someone else holds the edit lock
 * (409 with their name): returns that name, or null for any other error.
 */
export function saveRefusedBy(error) {
  const response = error && error.response;
  if (!response || response.status !== 409) return null;
  const editor = response.data && response.data.locked_by;
  return typeof editor === "string" && editor ? editor : null;
}
