import { describe, expect, it } from "vitest";
import { counts, isDone, mergeTasks, oldestDone, olderLeft } from "../taskList";

const done = id => ({ id, completed: true, progress: 100 });
const running = id => ({ id, completed: false, progress: 30, status: "PROGRESS" });

describe("the Tasks page's list", () => {
  it("knows a finished task", () => {
    expect(isDone(done(1))).toBe(true);
    expect(isDone({ id: 2, progress: 100 })).toBe(true);
    expect(isDone(running(3))).toBe(false);
  });

  it("adds older tasks without doubling the ones shown", () => {
    const shown = [running(9), { ...done(8), show: true }, done(7)];
    const merged = mergeTasks(shown, [done(7), done(6), { ...done(8), warnings: 2 }]);
    expect(merged.map(t => t.id)).toEqual([9, 8, 7, 6]);
    expect(merged[1]).toMatchObject({ show: true, warnings: 2 });
  });

  it("asks for what is older than the oldest finished one it has", () => {
    expect(oldestDone([running(2), done(8), done(5)])).toBe(5);
    expect(oldestDone([running(2)])).toBe(null);
  });

  it("knows how many finished tasks are not loaded", () => {
    expect(olderLeft({ done: 500 }, [running(900), done(8), done(5)])).toBe(498);
    expect(olderLeft({ done: 2 }, [done(8), done(5)])).toBe(0);
    expect(olderLeft(null, [done(8)])).toBe(0);
  });

  it("shows the server's counts, or counts the list without them", () => {
    const tasks = [running(3), done(2), { id: 1, status: "INTERRUPTED" }];
    const problem = t => t.status === "INTERRUPTED";
    expect(counts({ total: 700, running: 1, done: 690, problems: 12 }, tasks, problem))
      .toEqual({ all: 700, running: 1, done: 690, problems: 12 });
    expect(counts(null, tasks, problem)).toEqual({ all: 3, running: 1, done: 1, problems: 1 });
  });
});
