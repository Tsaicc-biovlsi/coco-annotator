import { describe, it, expect, vi, beforeAll, beforeEach } from "vitest";
import { mount } from "@vue/test-utils";
import { h, nextTick } from "vue";

// the real paper.js, drawing on a canvas that ignores everything
vi.mock("paper", async () => {
  const context = new Proxy({}, { get: (t, k) => (k in t ? t[k] : () => ({ data: [] })), set: (t, k, v) => ((t[k] = v), true) });
  HTMLCanvasElement.prototype.getContext = () => context;
  const paper = (await import("paper/dist/paper-core.js")).default;
  return { default: paper };
});

import axios from "axios";
import paper from "paper";
import Annotation from "@/components/annotator/Annotation.vue";
import i18n, { setLocale } from "@/i18n";

setLocale("en");
beforeAll(() => paper.setup(new paper.Size(200, 100)));

const KEYPOINTS = { keypointEdges: [], keypointLabels: ["a", "b", "c"], keypointColors: ["#f00", "#0f0", "#00f"], allCategories: [] };
const square = (x, y, w = 20, h = 20) => [[x, y, x + w, y, x + w, y + h, x, y + h]];

function setup(fields = {}) {
  const annotation = {
    id: 7, image_id: 1, category_id: 1, width: 200, height: 100, color: "#ff0000", metadata: {},
    segmentation: square(10, 10), keypoints: [10, 10, 2, 0, 0, 0, 0, 0, 0], isbbox: true, isrbbox: false, ...fields
  };
  const emit = vi.fn();
  const Parent = {
    data: () => ({ category: { id: 1, name: "c", annotations: [annotation] }, index: 0, isCurrent: true, showAnnotations: true }),
    methods: { setColor() {}, addKeypointEdge() {}, removeKeypointEdge() {} },
    render() {
      return this.category.annotations.length && h(Annotation, {
        ref: "a", annotation: this.category.annotations[0], index: 0, current: -1, hover: -1, opacity: 0.6, activeTool: "Select", ...KEYPOINTS
      });
    }
  };
  const wrapper = mount(Parent, {
    global: { plugins: [i18n], mocks: { $socket: { emit }, $store: { commit() {} } }, directives: { tooltip: {} } }
  });
  const vm = wrapper.vm.$refs.a;
  const receive = data => Annotation.sockets.annotation.call(vm, data);
  return { vm, emit, receive, annotation };
}

const keypoints = vm => vm.keypoints.exportJSON(vm.keypointLabels, 200, 100);

describe("another page's update of an annotation", () => {
  let page;
  beforeEach(async () => {
    page = setup();
    await nextTick();
  });
  const modify = fields => page.receive({ uuid: "x", action: "modify", annotation: { ...page.annotation, paper_object: null, ...fields } });

  it("does not take away keypoints placed here", () => {
    page.vm.addKeypoint(new paper.Point(0, 0), 2, 2);
    modify({ segmentation: square(50, 40) });
    expect(keypoints(page.vm)).toEqual([10, 10, 2, 100, 50, 2, 0, 0, 0]);
    expect(page.vm.compoundPath.bounds.x).toBe(50 - 100);
    // they are still to be saved
    expect(page.vm.isChanged()).toBe(true);
  });

  it("does not take away a shape drawn here", () => {
    page.vm.compoundPath.translate(new paper.Point(5, 0));
    modify({ keypoints: [30, 30, 2, 0, 0, 0, 0, 0, 0] });
    expect(page.vm.compoundPath.bounds.x).toBe(15 - 100);
    expect(keypoints(page.vm).slice(0, 3)).toEqual([30, 30, 2]);
    expect(page.vm.isChanged()).toBe(true);
  });

  it("brings its keypoints along, and is no change of this page", () => {
    modify({ keypoints: [30, 30, 2, 40, 40, 1, 0, 0, 0], segmentation: square(60, 10) });
    expect(keypoints(page.vm)).toEqual([30, 30, 2, 40, 40, 1, 0, 0, 0]);
    expect(page.vm.isChanged()).toBe(false);
    expect(page.vm.export({ auto: true })).toBe(null);
    expect(page.emit).not.toHaveBeenCalled();
  });

  it("goes on with the keypoint that was to be placed next", () => {
    page.vm.keypoint.next.label = "3";
    modify({ keypoints: [10, 10, 2, 40, 40, 2, 0, 0, 0] });
    expect(page.vm.keypoint.next.label).toBe("3");
  });

  it("saved there: its settings come along too", async () => {
    page.vm.receive({ ...page.annotation, paper_object: null, color: "#00ff00", metadata: { name: "left", note: "n" } }, true);
    await nextTick();
    expect([page.vm.name, page.vm.color, page.vm.$refs.metadata.export()]).toEqual(["left", "#00ff00", { note: "n" }]);
    expect(page.vm.isChanged()).toBe(false);
  });
});

describe("what a save sends of an annotation", () => {
  let page;
  beforeEach(async () => {
    page = setup();
    await nextTick();
  });

  it("nothing when it was not changed here", () => {
    expect(page.vm.isChanged()).toBe(false);
    expect(page.vm.export()).toBe(null);
  });

  it("only the time spent when it was only looked at", () => {
    page.vm.sessions.push({ start: 1, milliseconds: 5, tools: [] });
    const { data, saved } = page.vm.export();
    expect(Object.keys(data)).toEqual(["id", "sessions"]);
    saved();
    expect(page.vm.export()).toBe(null);
  });

  it("all of it when changed, until it is saved", () => {
    page.vm.addKeypoint(new paper.Point(0, 0), 2, 2);
    const { data, saved } = page.vm.export({ auto: true });
    expect(data).toMatchObject({ id: 7, isbbox: true, isrbbox: false, color: "#ff0000", keypoints: [10, 10, 2, 100, 50, 2, 0, 0, 0] });
    expect(data.compoundPath[0]).toBe("CompoundPath");
    expect(page.vm.isChanged()).toBe(true); // not answered yet
    page.vm.addKeypoint(new paper.Point(10, 0), 2, 3); // changed again meanwhile
    saved();
    expect(page.vm.isChanged()).toBe(true);
    page.vm.export().saved();
    expect(page.vm.isChanged()).toBe(false);
  });

  it("keypoints all removed are sent as removed", () => {
    page.vm.deleteKeypoint(page.vm.keypoints._labelled[1]);
    expect(page.vm.export().data.keypoints).toEqual([]);
  });

  it("the other pages are told of new keypoints once", () => {
    page.vm.sendKeypoints();
    expect(page.emit).not.toHaveBeenCalled();
    page.vm.addKeypoint(new paper.Point(0, 0), 2, 2);
    page.vm.sendKeypoints();
    page.vm.sendKeypoints();
    expect(page.emit).toHaveBeenCalledTimes(1);
    expect(page.emit.mock.calls[0][1].annotation.keypoints).toEqual([10, 10, 2, 100, 50, 2, 0, 0, 0]);
  });
});

describe("an empty annotation", () => {
  const empty = { segmentation: [], keypoints: [], isbbox: false };

  it("is not a change; a normal save removes it, an autosave does not", async () => {
    const page = setup(empty);
    await nextTick();
    const remove = vi.spyOn(axios, "delete").mockResolvedValue({});
    expect(page.vm.isChanged()).toBe(false);
    expect(page.vm.export({ auto: true })).toBe(null);
    expect(remove).not.toHaveBeenCalled();
    expect(page.vm.export()).toBe(null);
    expect(remove).toHaveBeenCalledTimes(1);
    remove.mockRestore();
  });

  it("just created by another page is left alone", async () => {
    const page = setup({ ...empty, live: true });
    await nextTick();
    const remove = vi.spyOn(axios, "delete").mockResolvedValue({});
    expect(page.vm.export()).toBe(null);
    expect(remove).not.toHaveBeenCalled();
    remove.mockRestore();
  });

  it("put back with changes that were not saved is saved", async () => {
    const page = setup({ unsaved: true });
    await nextTick();
    expect(page.vm.isChanged()).toBe(true);
    expect("unsaved" in page.annotation).toBe(false);
  });
});
