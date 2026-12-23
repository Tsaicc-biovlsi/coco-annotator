import { describe, it, expect } from "vitest";
import { heartbeatDue, HEARTBEAT_MS } from "../annotator/editLockRules";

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
