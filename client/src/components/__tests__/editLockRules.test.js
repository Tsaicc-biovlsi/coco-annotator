import { describe, it, expect } from "vitest";
import { heartbeatDue, HEARTBEAT_MS, idleStep, IDLE_MS, saveRefusedBy,
  editingBlocked, savingBlocked, shortcutAllowed, panelInputBlocked, lockHandover, reviewRefusedBy } from "../annotator/editLockRules";

const T = 1000000;

describe("renewing the edit lock while working", () => {
  const working = { now: T + HEARTBEAT_MS, lastBeat: T, lastInput: T + 5000, paused: false, holding: true };

  it("about once a minute while there is input", () => {
    expect(heartbeatDue(working)).toBe(true);
    expect(heartbeatDue({ ...working, now: T + HEARTBEAT_MS - 1 })).toBe(false);
  });

  it("not without input since the last renewal", () => {
    expect(heartbeatDue({ ...working, lastInput: T - 1 })).toBe(false);
  });

  it("not when idle or hidden, and not for a lock that is not ours", () => {
    expect(heartbeatDue({ ...working, paused: true })).toBe(false);
    expect(heartbeatDue({ ...working, holding: false })).toBe(false);
  });
});

describe("a hidden tab keeps its edit lock until really idle", () => {
  const working = { hidden: false, quietMs: 1000, paused: false, lockKept: false };

  it("working in a visible tab: nothing", () => {
    expect(idleStep(working)).toBe(null);
  });

  it("switching to another tab stops the time but keeps the lock", () => {
    expect(idleStep({ ...working, hidden: true })).toBe("stop-keep");
    // still hidden a little later: nothing more
    expect(idleStep({ hidden: true, quietMs: IDLE_MS - 1, paused: true, lockKept: true })).toBe(null);
  });

  it("hidden and without input for the idle time: the lock goes", () => {
    expect(idleStep({ hidden: true, quietMs: IDLE_MS + 1, paused: true, lockKept: true })).toBe("release");
    // once
    expect(idleStep({ hidden: true, quietMs: IDLE_MS + 60000, paused: true, lockKept: false })).toBe(null);
  });

  it("no input for the idle time in a visible tab: time and lock go together", () => {
    expect(idleStep({ ...working, quietMs: IDLE_MS + 1 })).toBe("stop");
    expect(idleStep({ hidden: false, quietMs: IDLE_MS + 60000, paused: true, lockKept: false })).toBe(null);
  });

  it("hidden when already idle for the idle time: nothing is kept", () => {
    expect(idleStep({ ...working, hidden: true, quietMs: IDLE_MS + 1 })).toBe("stop");
  });
});

describe("a save refused because someone else is editing", () => {
  it("gives the editor's name", () => {
    expect(saveRefusedBy({ response: { status: 409, data: { success: false, locked_by: "amy" } } })).toBe("amy");
  });

  it("is not any other failed save", () => {
    expect(saveRefusedBy({ response: { status: 500, data: { message: "boom" } } })).toBe(null);
    expect(saveRefusedBy({ response: { status: 409, data: {} } })).toBe(null);
    expect(saveRefusedBy({ response: { status: 403, data: { locked_by: "amy" } } })).toBe(null);
    expect(saveRefusedBy(new Error("Network Error"))).toBe(null);
    expect(saveRefusedBy(null)).toBe(null);
  });
});

describe("what is blocked without the edit lock", () => {
  const mine = { holder: "me", you: true, free: false, stale: false, reloading: false, canEdit: true };

  it("holding the lock: edit and save", () => {
    expect(editingBlocked(mine)).toBe(false);
    expect(savingBlocked(mine)).toBe(false);
  });

  it("someone else is editing: neither", () => {
    const theirs = { ...mine, holder: "amy", you: false };
    expect(editingBlocked(theirs)).toBe(true);
    expect(savingBlocked(theirs)).toBe(true);
  });

  it("the editor left, not taken over yet: neither", () => {
    const free = { ...mine, holder: null, you: false, free: true, stale: true };
    expect(editingBlocked(free)).toBe(true);
    expect(savingBlocked(free)).toBe(true);
  });

  it("got the lock after someone else had it: nothing until loaded again", () => {
    expect(editingBlocked({ ...mine, stale: true })).toBe(true);
    expect(savingBlocked({ ...mine, stale: true })).toBe(true);
    expect(editingBlocked({ ...mine, stale: true, reloading: true })).toBe(true);
    expect(savingBlocked({ ...mine, reloading: true })).toBe(true);
  });

  it("lock given up when idle and nobody took it: no editing until it is back, saving stays", () => {
    const idle = { ...mine, holder: null, you: false };
    expect(editingBlocked(idle)).toBe(true);
    expect(savingBlocked(idle)).toBe(false);
  });

  it("someone who may only look is not told they lost a lock", () => {
    const viewer = { ...mine, holder: null, you: false, canEdit: false };
    expect(editingBlocked(viewer)).toBe(false);
    expect(editingBlocked({ ...viewer, holder: "amy" })).toBe(true);
  });
});

describe("shortcuts while read-only", () => {
  it("all of them work when editing is allowed", () => {
    expect(shortcutAllowed("Delete Current Annotation", false)).toBe(true);
    expect(shortcutAllowed("Next Image", false)).toBe(true);
  });

  it("only looking around and changing image work when it is not", () => {
    ["Move Up Annotations", "Move Down Annotations", "Expand Category", "Collapse Category",
      "Next Image", "Previous Image", "Center Image", "Approve Or Done", "Reject"]
      .forEach(name => expect(shortcutAllowed(name, true)).toBe(true));
    ["New Annotation", "Delete Current Annotation", "Undo Last Action", "BBox Tool", "Rotated BBox Tool",
      "SAM Tool", "Polygon Tool", "Magic Wand Tool", "Keypoints Tool", "Brush Tool", "Eraser Tool", "Select Tool",
      "Copy Previous Annotations", "Clear Annotations", "Save",
      "Remove Current BBox", "Skip Keypoint", "Stop Keypoints", "Remove Current Polygon",
      "Increase Radius", "Decrease Radius", "Subtract Selection", "Something New"]
      .forEach(name => expect(shortcutAllowed(name, true)).toBe(false));
  });
});

describe("the side panels while read-only", () => {
  const inPanel = { type: "click", key: undefined, inPanel: true, viewOk: false, control: false };

  it("a click on what changes annotations does not arrive", () => {
    expect(panelInputBlocked(inPanel)).toBe(true);
    ["dblclick", "input", "change", "beforeinput", "paste", "drop"].forEach(type =>
      expect(panelInputBlocked({ ...inPanel, type })).toBe(true));
  });

  it("show / hide, the search box, changing image and closing a dialog do", () => {
    expect(panelInputBlocked({ ...inPanel, viewOk: true })).toBe(false);
    expect(panelInputBlocked({ ...inPanel, viewOk: true, type: "input", control: true })).toBe(false);
  });

  it("the canvas and the rest of the page are not its business", () => {
    expect(panelInputBlocked({ ...inPanel, inPanel: false })).toBe(false);
  });

  it("a press is stopped only in a control (so the list can still be scrolled)", () => {
    expect(panelInputBlocked({ ...inPanel, type: "mousedown" })).toBe(false);
    expect(panelInputBlocked({ ...inPanel, type: "mousedown", control: true })).toBe(true);
  });

  it("keys: no typing and no pressing a focused button, shortcuts go on", () => {
    expect(panelInputBlocked({ ...inPanel, type: "keydown", key: "a", control: true })).toBe(true);
    expect(panelInputBlocked({ ...inPanel, type: "keydown", key: "Enter" })).toBe(true);
    expect(panelInputBlocked({ ...inPanel, type: "keydown", key: " " })).toBe(true);
    expect(panelInputBlocked({ ...inPanel, type: "keydown", key: "n" })).toBe(false);
    expect(panelInputBlocked({ ...inPanel, type: "keydown", key: "Escape", control: true })).toBe(false);
    expect(panelInputBlocked({ ...inPanel, type: "keydown", key: "Tab", control: true })).toBe(false);
  });
});

describe("after the connection dropped and came back", () => {
  const mine = { holder: "me", you: true, free: false, stale: false, reloading: false, canEdit: true };

  it("nothing is edited or saved until the server has said who holds the lock", () => {
    expect(editingBlocked(mine)).toBe(false);
    expect(savingBlocked(mine)).toBe(false);
    expect(editingBlocked({ ...mine, checking: true })).toBe(true);
    expect(savingBlocked({ ...mine, checking: true })).toBe(true);
  });

  it("the same generation: nobody else had the lock, the page goes on", () => {
    expect(lockHandover({ you: true, gen: 7, knownGen: 7, recheck: true })).toBe(false);
  });

  it("another generation: someone else edited, load again first", () => {
    expect(lockHandover({ you: true, gen: 9, knownGen: 7, recheck: true })).toBe(true);
    // also when the page only was idle and never noticed
    expect(lockHandover({ you: true, gen: 9, knownGen: 7, recheck: false })).toBe(true);
  });

  it("cannot be told: counts as changed after a dropped connection only", () => {
    expect(lockHandover({ you: true, gen: null, knownGen: 7, recheck: true })).toBe(true);
    expect(lockHandover({ you: true, gen: 7, knownGen: null, recheck: true })).toBe(true);
    expect(lockHandover({ you: true, gen: undefined, knownGen: null, recheck: false })).toBe(false);
    expect(lockHandover({ you: true, gen: 7, knownGen: null, recheck: false })).toBe(false);
  });

  it("not ours: nothing to load for (the page is read-only)", () => {
    expect(lockHandover({ you: false, gen: 9, knownGen: 7, recheck: true })).toBe(false);
  });
});

describe("a review action refused because someone else is editing", () => {
  it("gives their name", () => {
    expect(reviewRefusedBy({ response: { status: 409, data: { locked_by: "amy", code: "locked" } } })).toBe("amy");
  });

  it("is not any other refusal", () => {
    expect(reviewRefusedBy({ response: { status: 403, data: { message: "Only reviewers" } } })).toBe(null);
    expect(reviewRefusedBy(new Error("network"))).toBe(null);
  });
});
