import { describe, it, expect } from "vitest";
import { changedParts, savedStep, outdatedBy } from "@/components/annotator/saveRules";

describe("changedParts", () => {
  const base = { shape: "s", keypoints: "k", info: "i" };
  it("names what differs from what the server has", () => {
    expect(changedParts(base, { ...base })).toEqual([]);
    expect(changedParts(base, { ...base, keypoints: "x" })).toEqual(["keypoints"]);
    expect(changedParts(null, base)).toEqual(["shape", "keypoints", "info"]);
  });
});

describe("savedStep", () => {
  it("the next version of another page is shown", () => {
    expect(savedStep({ mine: 4, theirs: 5, own: false, clash: false })).toBe("apply");
  });
  it("one it already has: shown again unless changed here, an older one is not", () => {
    expect(savedStep({ mine: 5, theirs: 5, own: false, clash: false })).toBe("apply");
    expect(savedStep({ mine: 5, theirs: 5, own: false, clash: true })).toBe(null);
    expect(savedStep({ mine: 6, theirs: 5, own: false, clash: false })).toBe(null);
  });
  it("out of date when one was missed, or both changed the same annotation", () => {
    expect(savedStep({ mine: 4, theirs: 6, own: false, clash: false })).toBe("outdated");
    expect(savedStep({ mine: 4, theirs: 5, own: false, clash: true })).toBe("outdated");
  });
  it("this page's own save only counts up", () => {
    expect(savedStep({ mine: 4, theirs: 5, own: true, clash: false })).toBe("adopt");
    expect(savedStep({ mine: 4, theirs: 7, own: true, clash: true })).toBe("adopt");
  });
  it("nothing before the image is loaded", () => {
    expect(savedStep({ mine: null, theirs: 5, own: false, clash: false })).toBe(null);
  });
});

describe("outdatedBy", () => {
  const refused = data => ({ response: { status: 409, data } });
  it("the version, from a save refused for it", () => {
    expect(outdatedBy(refused({ code: "version", version: 8 }))).toBe(8);
    expect(outdatedBy(refused({ code: "version" }))).toBe(0);
  });
  it("null for other errors (someone else's lock too)", () => {
    expect(outdatedBy(refused({ locked_by: "amy" }))).toBe(null);
    expect(outdatedBy({ response: { status: 500, data: { code: "version" } } })).toBe(null);
    expect(outdatedBy(new Error("network"))).toBe(null);
  });
});
