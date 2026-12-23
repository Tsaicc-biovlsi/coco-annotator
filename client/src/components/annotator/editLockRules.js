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

/**
 * Whether changing the annotations is blocked. ``lock``: holder (who has
 * the edit lock), you (it is ours), free (the editor we watched has left),
 * stale (someone else has had it since this page loaded the annotations),
 * reloading (loading them again), checking (the connection dropped and who
 * has the lock now is not known yet), outdated (another page has saved the
 * image while this one had changes of its own), canEdit (may edit the
 * dataset at all).
 */
export function editingBlocked(lock) {
  if (lock.checking || lock.reloading || lock.stale || lock.outdated || lock.free) return true;
  if (lock.holder && !lock.you) return true;
  // may edit but does not have the lock (given up when idle, not yet back)
  return !!lock.canEdit && !lock.you;
}

/**
 * Whether saving is blocked: someone else is editing, or what this page
 * shows may be older than what they saved.
 */
export function savingBlocked(lock) {
  if (lock.checking || lock.reloading || lock.stale || lock.outdated || lock.free) return true;
  return !!lock.holder && !lock.you;
}

/**
 * Shortcuts that only change what is shown or which image is open, and the
 * review ones (a review is not part of the annotations).
 */
const VIEW_SHORTCUTS = [
  "Approve Or Done",
  "Reject",
  "Move Up Annotations",
  "Move Down Annotations",
  "Expand Category",
  "Collapse Category",
  "Next Image",
  "Previous Image",
  "Center Image"
];

/** Whether a shortcut still works while editing is blocked. */
export function shortcutAllowed(name, blocked) {
  return !blocked || VIEW_SHORTCUTS.includes(name);
}

/** The events the side panels are kept from while editing is blocked. */
export const BLOCKED_INPUT_EVENTS = ["click", "dblclick", "mousedown", "keydown", "beforeinput", "input", "change", "paste", "drop"];

/**
 * Whether an input event in the annotator is kept from its target while
 * editing is blocked. inPanel: inside a side panel or a dialog; viewOk:
 * inside something that only changes the view (or closes a dialog);
 * control: in a form control.
 */
export function panelInputBlocked({ type, key, inPanel, viewOk, control }) {
  if (!inPanel || viewOk) return false;
  // a press alone changes nothing, except in a control (a list opens, a slider moves)
  if (type === "mousedown") return !!control;
  if (type === "keydown") {
    if (key === "Tab" || key === "Escape") return false;
    // typing in a control, or pressing a focused button; other keys stay shortcuts
    return !!control || key === "Enter" || key === " ";
  }
  return true;
}

/**
 * Whether the edit lock we have just been given was someone else's since we
 * last had it, so that the annotations must be loaded again before anything
 * is edited. gen: the lock's generation the server reports (it goes up each
 * time the lock goes to another person); knownGen: the one this page last
 * held the lock at; recheck: this is the answer asked for after the
 * connection came back. Without both numbers nothing can be told: after a
 * dropped connection that counts as changed, otherwise not.
 */
export function lockHandover({ you, gen, knownGen, recheck }) {
  if (!you) return false;
  if (gen != null && knownGen != null) return gen !== knownGen;
  return !!recheck;
}

/**
 * Who else is editing, from a review action the server refused for that
 * reason (409 with their name), or null. The same answer as a refused save.
 */
export const reviewRefusedBy = saveRefusedBy;
