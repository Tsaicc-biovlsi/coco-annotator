import { describe, it, expect, vi } from "vitest";

vi.mock("paper", async () => {
  const context = new Proxy({}, { get: (t, k) => (k in t ? t[k] : () => ({ data: [] })), set: (t, k, v) => ((t[k] = v), true) });
  HTMLCanvasElement.prototype.getContext = () => context;
  return { default: (await import("paper/dist/paper-core.js")).default };
});
vi.mock("axios", () => ({ default: { delete: vi.fn() } }));

import axios from "axios";
import Annotator from "@/views/Annotator.vue";

const { clearAnnotations, clearedCategories, tickCategories } = Annotator.methods;

/** An image with an annotation of category 1; categoryIds is what label mode shows. */
function page(state = {}) {
  const category = (id, n) => ({
    category: { id, annotations: Array.from({ length: n }, (_, i) => ({ id: id * 10 + i })) },
    annotationRefs: () => []
  });
  const categories = [category(1, 1), category(2, 0), category(3, 0)];
  return {
    image: { id: 5, categoryIds: [1, 2] }, ticked: null, current: {}, categoryRefs: () => categories,
    $toastr: { info: vi.fn(), success: vi.fn() }, $t: key => key, axiosReqestError: vi.fn(),
    clearAnnotations, clearedCategories, tickCategories, ...state
  };
}

async function clear(p, left) {
  axios.delete.mockResolvedValueOnce({ data: { success: true, deleted: 1, category_ids: left } });
  p.clearAnnotations();
  await vi.waitFor(() => expect(p.$toastr.success).toHaveBeenCalled());
}

describe("clearing the annotations", () => {
  it("leaves the ticks, without the category that was only drawn", async () => {
    const p = page();
    await clear(p, [2]);
    expect(p.image.categoryIds).toEqual([2]);
    expect(p.ticked).toBe(null); // nothing to save
    // the next tick sends just the ticks
    p.tickCategories([...p.image.categoryIds, 3]);
    expect(p.ticked).toEqual([2, 3]);
  });

  it("and those not saved yet", async () => {
    const p = page();
    p.tickCategories([1, 2, 3]);
    await clear(p, [2]);
    expect(p.image.categoryIds).toEqual([2, 3]);
    expect(p.ticked).toEqual([2, 3]);
  });
});
