import { describe, it, expect } from "vitest";
import { emptyKeyAnswer, newAnnotationCategory } from "../annotator/annotatorKeys";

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

describe("Space: the category a new annotation goes to", () => {
  it("the selected category", () => {
    expect(newAnnotationCategory(2, 5)).toBe(2);
    expect(newAnnotationCategory(0, 1)).toBe(0);
  });

  it("the only category, when none is selected", () => {
    expect(newAnnotationCategory(-1, 1)).toBe(0);
    expect(newAnnotationCategory(null, 1)).toBe(0);
  });

  it("none when there are several and none is selected", () => {
    expect(newAnnotationCategory(-1, 3)).toBe(-1);
    expect(newAnnotationCategory(-1, 0)).toBe(-1);
  });

  it("a selection that is no longer there counts as none", () => {
    expect(newAnnotationCategory(4, 1)).toBe(0);
    expect(newAnnotationCategory(4, 2)).toBe(-1);
  });
});
