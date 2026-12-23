import { describe, it, expect, vi, beforeEach } from "vitest";
import { shallowMount, flushPromises } from "@vue/test-utils";
import { createStore } from "vuex";

const get = vi.fn();
vi.mock("axios", () => ({ default: { get: (...args) => get(...args) } }));

import StorageBanner from "@/components/StorageBanner.vue";
import i18n, { setLocale } from "@/i18n";

setLocale("en");

const DISK_OK = { level: "ok", percent: 40, free: 5e11 };
const DISK_FULL = { level: "critical", percent: 97, free: 1e9 };
const LATE = { state: "late", at: "2026-12-20T19:00:00Z", days: 3, bytes: 31650341, warn_days: 2 };

async function show(level, admin = true) {
  get.mockReset();
  get.mockResolvedValue({ data: level });
  const store = createStore({ modules: { user: { namespaced: true, getters: { isAdmin: () => admin } } } });
  const wrapper = shallowMount(StorageBanner, { global: { plugins: [i18n, store], stubs: { RouterLink: { template: "<a><slot/></a>" } } } });
  await flushPromises();
  return wrapper;
}
const notices = wrapper => wrapper.findAll("[role=alert]").map(n => n.text());

describe("the notice admins see on every page", () => {
  beforeEach(() => vi.useRealTimers());

  it("says when there has been no backup for days", async () => {
    const [text, ...rest] = notices(await show({ disks: [DISK_OK], backup: LATE }));
    expect(text).toContain("No new database backup for 3 days");
    expect(rest).toEqual([]);
  });

  it("and when there never was one", async () => {
    expect(notices(await show({ disks: [DISK_OK], backup: { state: "none", at: null } }))[0]).toContain("no database backup");
  });

  it("is silent while backups are made, or cannot be seen", async () => {
    expect(notices(await show({ disks: [DISK_OK], backup: { state: "ok", days: 0 } }))).toEqual([]);
    expect(notices(await show({ disks: [DISK_OK], backup: { state: "unknown" } }))).toEqual([]);
  });

  it("a full disk is said as well, each closed by itself", async () => {
    const wrapper = await show({ disks: [DISK_FULL], backup: LATE });
    expect(notices(wrapper)).toHaveLength(2);
    await wrapper.findAll("[role=alert]")[0].find("button").trigger("click");
    expect(notices(wrapper)).toHaveLength(1);
    expect(notices(wrapper)[0]).toContain("backup");
  });

  it("closed, it comes back when another day passed without one", async () => {
    const wrapper = await show({ disks: [DISK_OK], backup: LATE });
    await wrapper.find("[role=alert] button").trigger("click");
    await wrapper.vm.check();
    await flushPromises();
    expect(notices(wrapper)).toEqual([]);
    get.mockResolvedValue({ data: { disks: [DISK_OK], backup: { ...LATE, days: 4 } } });
    await wrapper.vm.check();
    await flushPromises();
    expect(notices(wrapper)[0]).toContain("4 days");
  });

  it("only admins ask", async () => {
    expect(notices(await show({ disks: [DISK_FULL], backup: LATE }, false))).toEqual([]);
    expect(get).not.toHaveBeenCalled();
  });
});
