import { describe, it, expect, vi } from "vitest";

vi.mock("paper", async () => {
  const context = new Proxy({}, { get: (t, k) => (k in t ? t[k] : () => ({ data: [] })), set: (t, k, v) => ((t[k] = v), true) });
  HTMLCanvasElement.prototype.getContext = () => context;
  return { default: (await import("paper/dist/paper-core.js")).default };
});

import Annotator from "@/views/Annotator.vue";

const { save, saveIfChanged, keepsUnsaved, leaveQuestion, onPageHide } = Annotator.methods;

/** The annotator as far as saving looks at it: the connection dropped, a change is not saved. */
function page(state = {}) {
  return {
    saveBlocked: true, lockChecking: true, outdated: false, lockStale: false, dirty: true,
    permissions: { dataset: { edit: true } }, autosave: { ready: true, saving: false, prefs: "p" },
    prefsSignature: () => "p", isDirty() { return this.dirty; }, unsaved() { return this.dirty ? "x" : ""; },
    $toastr: { warning: vi.fn(), error: vi.fn() }, $t: key => key,
    save, saveIfChanged, keepsUnsaved, leaveQuestion, onPageHide, ...state
  };
}

async function leave(p, how = "saveIfChanged") {
  const done = vi.fn(), onError = vi.fn();
  const saved = await p[how](done, { onError });
  return { left: done.mock.calls.length === 1, asked: onError.mock.calls.length === 1, saved };
}

describe("leaving while nothing can be saved", () => {
  it("asks when there are changes the server does not have", async () => {
    expect(await leave(page())).toEqual({ left: false, asked: true, saved: false });
    expect(await leave(page(), "save")).toEqual({ left: false, asked: true, saved: false });
    expect(await leave(page({ lockChecking: false, outdated: true }))).toEqual({ left: false, asked: true, saved: false });
  });

  it("does not when there are none", async () => {
    expect(await leave(page({ dirty: false }))).toEqual({ left: true, asked: false, saved: true });
    // only the tools' own settings changed
    expect(await leave(page({ dirty: false, prefsSignature: () => "other" }))).toEqual({ left: true, asked: false, saved: true });
  });

  it("nor on a page that only shows what someone else edits", async () => {
    expect(await leave(page({ lockChecking: false, lockStale: true }))).toEqual({ left: true, asked: false, saved: true });
    expect(await leave(page({ lockStale: true }))).toEqual({ left: true, asked: false, saved: true });
  });

  it("a save by hand says that it is not saved, the autosave keeps quiet", async () => {
    const p = page();
    expect(await p.save()).toBe(false);
    expect(p.$toastr.warning).toHaveBeenCalledWith("annotator.notSavedYet");
    p.$toastr.warning.mockClear();
    expect(await p.save(null, { auto: true })).toBe(false);
    expect(p.$toastr.warning).not.toHaveBeenCalled();
  });

  it("says why in the question", () => {
    expect(page().leaveQuestion()).toBe("annotator.leaveChecking");
    expect(page({ lockChecking: false }).leaveQuestion()).toBe("annotator.leaveUnsaved");
  });

  it("closing the tab: the browser asks", () => {
    const unload = p => {
      const event = new Event("beforeunload", { cancelable: true });
      p.onPageHide(event);
      return event.defaultPrevented;
    };
    expect(unload(page())).toBe(true);
    expect(unload(page({ dirty: false }))).toBe(false);
    expect(unload(page({ lockChecking: false, lockStale: true }))).toBe(false);
  });
});
