<template>
  <div v-if="shown.length" class="storage-banners">
    <div v-for="notice in shown" :key="notice.key" class="storage-banner" role="alert">
      <i class="fa fa-exclamation-triangle" />
      <span>{{ notice.text }}</span>
      <RouterLink class="btn btn-sm btn-light" :to="{ name: 'admin', query: { tab: 'storage' } }">{{ $t('storage.bannerOpen') }}</RouterLink>
      <button type="button" class="btn-close btn-close-white" :aria-label="$t('adminPanel.close')" @click="closed[notice.key] = notice.size" />
    </div>
  </div>
</template>

<script>
import axios from "axios";
import { formatSize } from "@/libs/formatSize";
import { backupLate, backupText } from "@/libs/backupState";

const CHECK_EVERY = 5 * 60 * 1000;

/** For admins, on every page: a disk the site writes to is almost full, or
 *  there has been no new database backup for days. */
export default {
  name: "StorageBanner",
  data() {
    // closed: how bad it was when it was closed (worse than that: said again)
    return { disk: null, backup: null, closed: {}, timer: null };
  },
  computed: {
    isAdmin() {
      return this.$store.getters["user/isAdmin"];
    },
    notices() {
      const notices = [];
      if (this.disk) {
        const { percent, free } = this.disk;
        notices.push({ key: "disk", size: percent, text: this.$t("storage.banner", { percent, free: formatSize(free) }) });
      }
      if (backupLate(this.backup)) {
        notices.push({ key: "backup", size: this.backup.days || 0, text: backupText(this.backup, this.$t) });
      }
      return notices;
    },
    shown() {
      return this.notices.filter(n => !(n.key in this.closed) || n.size > this.closed[n.key]);
    }
  },
  watch: {
    isAdmin: {
      handler(admin) {
        clearInterval(this.timer);
        this.disk = this.backup = null;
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
    check() {
      return axios
        .get("/api/admin/storage/level")
        .then(r => {
          this.disk = (r.data.disks || []).find(d => d.level === "critical") || null;
          this.backup = r.data.backup || null;
        })
        .catch(() => {});
    }
  }
};
</script>

<style scoped>
.storage-banners {
  position: fixed;
  bottom: 16px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 1900;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.storage-banner {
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
