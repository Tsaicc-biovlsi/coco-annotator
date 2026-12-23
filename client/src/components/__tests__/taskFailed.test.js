import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("axios", () => ({ default: { get: vi.fn() } }));

import axios from "axios";
import Dataset from "@/views/Dataset.vue";
import en from "@/i18n/locales/en.json";

const { pollTask, taskFailed } = Dataset.methods;
const { taskProgress } = Dataset.sockets;

/** The dataset page as far as its tasks go. */
function page(state = {}) {
  return {
    scan: { id: null, progress: 0 }, importing: { id: null, progress: 0, warnings: 0, errors: 0 },
    exporting: { id: null, progress: 0 }, preannotating: { id: null, progress: 0 }, taskPolls: {},
    $toastr: { error: vi.fn() }, $t: key => key, updatePage: vi.fn(), pollTask, taskFailed, taskProgress, ...state
  };
}

/** The tasks API: the task, and its log. */
function server(task, logs = []) {
  axios.get.mockImplementation(async url => ({ data: url.endsWith("/logs") ? { logs } : task }));
}

const TITLES = { scan: "dataset.scanFailed", importing: "dataset.importFailed", exporting: "dataset.exportFailed" };

describe("a task that fails", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it.each(Object.keys(TITLES))("%s: the page says why, and its button works again", key => {
    const p = page({ [key]: { id: 4, progress: 60 } });
    p.taskProgress({ id: 4, progress: 100, failed: true, message: "No such folder", errors: 1 });
    expect(p.$toastr.error.mock.calls.map(c => c.slice(0, 2))).toEqual([["No such folder", TITLES[key]]]);
    expect(p[key]).toMatchObject({ id: null, progress: 0 }); // (100 would say that it is done)
    expect(en.dataset[TITLES[key].split(".")[1]]).toBeTruthy();
  });

  it("another page's task is not its business", () => {
    const p = page({ scan: { id: 4, progress: 60 } });
    p.taskProgress({ id: 5, progress: 100, failed: true, message: "x" });
    expect(p.$toastr.error).not.toHaveBeenCalled();
    expect(p.scan.id).toBe(4);
  });

  it.each(["scan", "importing"])("%s: also when it failed before the page knew its number", async key => {
    const p = page({ [key]: { id: 4, progress: 0 } });
    server({ failed: true, completed: true }, ["[1] [INFO] a", "[2] [ERROR] Scan failed: gone", "[3] [INFO] Traceback"]);
    p.pollTask(key);
    await vi.waitFor(() => expect(p.$toastr.error).toHaveBeenCalled());
    expect(p.$toastr.error.mock.calls[0].slice(0, 2)).toEqual(["Scan failed: gone", TITLES[key]]);
    expect(p[key]).toMatchObject({ id: null, progress: 0 });
  });

  it("one that goes on is asked after until it is done", async () => {
    const p = page({ scan: { id: 4, progress: 0 } });
    server({ failed: false, completed: false });
    p.pollTask("scan");
    await vi.advanceTimersByTimeAsync(10);
    expect(p.scan.progress).toBe(0);
    server({ failed: false, completed: true });
    await vi.advanceTimersByTimeAsync(2000);
    expect(p.scan.progress).toBe(100);
    expect(p.$toastr.error).not.toHaveBeenCalled();
  });
});
