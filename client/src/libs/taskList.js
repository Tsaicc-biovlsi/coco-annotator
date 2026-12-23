/** The Tasks page's list: the server sends every unfinished task and only
 * the newest finished ones; older ones are loaded on request. */

export function isDone(task) {
  return !!(task.completed || task.progress >= 100);
}

/** Tasks already shown, with newly loaded ones added or replacing theirs. */
export function mergeTasks(shown, loaded) {
  const byId = new Map(shown.map(t => [t.id, t]));
  (loaded || []).forEach(t => byId.set(t.id, { ...(byId.get(t.id) || {}), ...t }));
  return [...byId.values()];
}

/** The id to ask "finished tasks before this one" with (null: none loaded). */
export function oldestDone(tasks) {
  const ids = tasks.filter(isDone).map(t => t.id);
  return ids.length ? Math.min(...ids) : null;
}

/** How many finished tasks the server has that are not loaded yet. */
export function olderLeft(summary, tasks) {
  if (!summary || summary.done == null) return 0;
  return Math.max(0, summary.done - tasks.filter(isDone).length);
}

/** The numbers on the page's cards: the server's counts when it sent them
 * (they cover tasks that are not loaded), else counted from the list. */
export function counts(summary, tasks, hasProblem) {
  if (summary && summary.total != null) {
    return { all: summary.total, running: summary.running, done: summary.done, problems: summary.problems };
  }
  const c = { all: tasks.length, running: 0, done: 0, problems: 0 };
  tasks.forEach(t => {
    if (isDone(t)) c.done++;
    else if (t.status !== "INTERRUPTED") c.running++;
    if (hasProblem(t)) c.problems++;
  });
  return c;
}
