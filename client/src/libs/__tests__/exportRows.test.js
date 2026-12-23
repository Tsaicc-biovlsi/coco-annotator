import { describe, it, expect } from "vitest";
import { inUse, sortRows, chosen } from "../exportRows";

const rows = [
  { id: 1, dataset: "boats", kind: "COCO", bytes: 500, created_at: "2026-12-01T10:00:00Z", queued: 0, running: 0 },
  { id: 2, dataset: "Apples", kind: "YOLO-detect", bytes: 9000, created_at: "2026-12-03T10:00:00Z", queued: 1, running: 0 },
  { id: 3, dataset: null, kind: "YOLO-segment", bytes: null, created_at: "2026-12-02T10:00:00Z", queued: 0, running: 1 },
  { id: 4, dataset: "boats", kind: "YOLO-detect", bytes: 500, created_at: "2026-12-04T10:00:00Z", queued: 0, running: 0 }
];
const ids = list => list.map(row => row.id);

describe("the list of export files", () => {
  it("an export a training waits for or uses is in use", () => {
    expect(rows.map(inUse)).toEqual([false, true, true, false]);
  });

  it("sorts by size, both ways, without changing the list given", () => {
    expect(ids(sortRows(rows, "bytes", true))).toEqual([2, 4, 1, 3]);
    expect(ids(sortRows(rows, "bytes", false))).toEqual([3, 4, 1, 2]);
    expect(ids(rows)).toEqual([1, 2, 3, 4]);
  });

  it("sorts by dataset (whatever the case), kind, age and use", () => {
    expect(ids(sortRows(rows, "dataset", false))).toEqual([3, 2, 4, 1]);
    expect(ids(sortRows(rows, "kind", false))).toEqual([1, 4, 2, 3]);
    expect(ids(sortRows(rows, "created", true))).toEqual([4, 2, 3, 1]);
    expect(ids(sortRows(rows, "use", true))).toEqual([3, 2, 4, 1]);
  });

  it("what is chosen leaves out the ones in use and adds up the sizes", () => {
    expect(chosen(rows, [1, 2, 3, 4])).toEqual({ ids: [1, 4], count: 2, bytes: 1000 });
    expect(chosen(rows, [])).toEqual({ ids: [], count: 0, bytes: 0 });
    expect(chosen(rows, [99])).toEqual({ ids: [], count: 0, bytes: 0 });
  });
});
