<template>
  <div v-if="disk && !hidden" class="storage-banner" role="alert">
    <i class="fa fa-exclamation-triangle" />
    <span>{{ $t('storage.banner', { percent: disk.percent, free: size(disk.free) }) }}</span>
    <RouterLink class="btn btn-sm btn-light" :to="{ name: 'admin', query: { tab: 'storage' } }">{{ $t('storage.bannerOpen') }}</RouterLink>
    <button type="button" class="btn-close btn-close-white" :aria-label="$t('adminPanel.close')" @click="hidden = true" />
  </div>
</template>

<script>
import axios from "axios";
import { formatSize } from "@/libs/formatSize";

const CHECK_EVERY = 5 * 60 * 1000;

/** For admins, on every page: a disk the site writes to is almost full. */
export default {
  name: "StorageBanner",
  data() {
    return { disk: null, hidden: false, timer: null };
  },
  computed: {
    isAdmin() {
      return this.$store.getters["user/isAdmin"];
    }
  },
  watch: {
    isAdmin: {
      handler(admin) {
        clearInterval(this.timer);
        this.disk = null;
        if (!admin) return;
        this.check();
        this.timer = setInterval(() => !document.hidden && this.check(), CHECK_EVERY);
      },
      immediate: true
    }
  },
  beforeUnmount() {
    clearInterval(this.timer);
  },
  methods: {
    size: formatSize,
    check() {
      axios
        .get("/api/admin/storage/level")
        .then(r => {
          const full = (r.data.disks || []).filter(d => d.level === "critical");
          // fuller than when it was closed: say so again
          if (full.length && this.disk && full[0].percent > this.disk.percent) this.hidden = false;
          this.disk = full[0] || null;
        })
        .catch(() => {});
    }
  }
};
</script>

<style scoped>
.storage-banner {
  position: fixed;
  bottom: 16px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 1900;
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: calc(100vw - 24px);
  padding: 10px 14px;
  border-radius: 10px;
  background: #c62f3b;
  color: #fff;
  font-size: 0.92rem;
  box-shadow: 0 4px 18px rgba(0, 0, 0, 0.35);
}
</style>
