import { describe, it, expect, vi, beforeEach } from "vitest";
import { shallowMount } from "@vue/test-utils";
import { nextTick } from "vue";

vi.mock("paper", () => ({ default: { Color: class {}, Group: class {}, Point: class {} } }));

import Category from "@/components/annotator/Category.vue";
import i18n, { setLocale } from "@/i18n";

setLocale("en");

function setup() {
  const category = {
    id: 3, name: "fish", color: "#111111", keypoint_labels: ["a"], keypoint_edges: [], keypoint_colors: ["#ff0000"],
    supercategories: [], annotations: []
  };
  const wrapper = shallowMount(Category, {
    global: { plugins: [i18n], stubs: { KeypointsDefinition: { template: "<i/>", data: () => ({ valid: true }) } } },
    props: {
      category, index: 0, current: { category: -1, annotation: -1 }, hover: { category: -1, annotation: -1 }, opacity: 1,
      categorysearch: "", activeTool: "Select", allCategories: [category]
    }
  });
  return { wrapper, vm: wrapper.vm };
}

describe("a category's settings in a save", () => {
  let vm, wrapper;
  beforeEach(async () => {
    ({ vm, wrapper } = setup());
    await nextTick();
  });

  it("are not sent when they were not changed here", () => {
    expect(vm.export()).toBe(null);
    expect(vm.unsaved()).toBe("");
  });

  it("only the changed one is sent, once", async () => {
    vm.color = "#222222";
    await nextTick();
    const { data, saved } = vm.export();
    expect(data).toEqual({ id: 3, color: "#222222", annotations: [] });
    saved();
    expect(vm.export()).toBe(null);
    // closing the dialog does not put the old colour back
    vm.resetCategorySettings();
    expect(vm.color).toBe("#222222");
  });

  it("keypoints changed in the dialog are sent", async () => {
    vm.keypoint = { labels: ["a", "b"], edges: [[1, 2]], colors: ["#ff0000", "#00ff00"] };
    await nextTick();
    expect(vm.export().data).toEqual({
      id: 3, keypoint_labels: ["a", "b"], keypoint_edges: [[1, 2]], keypoint_colors: ["#ff0000", "#00ff00"], annotations: []
    });
  });

  it("another page's settings are shown and are no change; ones changed here stay", async () => {
    vm.color = "#222222";
    await nextTick();
    vm.receive({ id: 3, color: "#333333", keypoint_labels: ["x"], keypoint_colors: ["#0000ff"] });
    await nextTick();
    expect(vm.category.keypoint_labels).toEqual(["x"]);
    expect(vm.keypoint.labels).toEqual(["x"]);
    expect(vm.export().data).toEqual({ id: 3, color: "#222222", annotations: [] });
  });

  it("loaded again: what is loaded is no change", async () => {
    vm.color = "#222222";
    await nextTick();
    await wrapper.setProps({ category: { ...vm.category, color: "#444444", keypoint_labels: ["n"] } });
    await nextTick();
    expect(vm.color).toBe("#444444");
    expect(vm.export()).toBe(null);
  });
});
