import { describe, it, expect } from "vitest";
import { heartbeatDue, HEARTBEAT_MS, idleStep, IDLE_MS, saveRefusedBy } from "../annotator/editLockRules";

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
