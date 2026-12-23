import { describe, it, expect } from "vitest";
import { emptyKeyAnswer } from "../annotator/annotatorKeys";

describe("the empty image question", () => {
  it("N again confirms the image is empty, as Enter does", () => {
    expect(emptyKeyAnswer("n", true)).toBe("yes");
    expect(emptyKeyAnswer("N", true)).toBe("yes");
    expect(emptyKeyAnswer("Enter", true)).toBe("yes");
    expect(emptyKeyAnswer("y", false)).toBe("yes");
  });

  it("Esc goes back to annotating", () => {
    expect(emptyKeyAnswer("Escape", true)).toBe("stay");
  });

  it("S moves on without submitting, only where that is offered", () => {
    expect(emptyKeyAnswer("s", true)).toBe("skip");
    expect(emptyKeyAnswer("s", false)).toBe(null);
  });

  it("other keys do nothing", () => {
    expect(emptyKeyAnswer("p", true)).toBe(null);
    expect(emptyKeyAnswer(" ", true)).toBe(null);
  });
});
