<template>
  <div>
    <div v-if="error" class="alert alert-danger">{{ error }}</div>
    <div v-else-if="!report" class="text-muted p-4 text-center"><i class="fa fa-spinner fa-spin" /> {{ $t('storage.measuring') }}</div>
    <template v-else>
      <div class="card shadow-sm p-3 mb-3">
        <div class="d-flex align-items-center mb-2">
          <h6 class="mb-0 me-auto"><i class="fa fa-hdd-o" /> {{ $t('storage.disks') }}</h6>
          <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="loading" :title="$t('adminPanel.refresh')" @click="load(true)">
            <i class="fa fa-refresh" :class="{ 'fa-spin': loading }" />
          </button>
        </div>
        <div v-for="(disk, i) in report.disks" :key="i" class="disk">
          <div class="d-flex flex-wrap justify-content-between small mb-1">
            <span>
              <span v-for="f in disk.folders" :key="f" class="folder">{{ $t('storage.folder.' + f) }}</span>
            </span>
            <span>
              <strong :class="'level-' + disk.level">{{ disk.percent }}%</strong>
              · {{ $t('storage.usedOf', { used: size(disk.used), total: size(disk.total) }) }}
              · {{ $t('storage.free', { free: size(disk.free) }) }}
            </span>
          </div>
          <div class="progress" role="progressbar" :aria-valuenow="disk.percent" aria-valuemin="0" aria-valuemax="100">
            <div class="progress-bar" :class="barClass(disk.level)" :style="{ width: Math.min(100, disk.percent) + '%' }" />
          </div>
          <div v-if="disk.level !== 'ok'" class="small mt-1" :class="'level-' + disk.level">
            <i class="fa fa-exclamation-triangle" />
            {{ $t('storage.' + disk.level, { n: disk.level === 'critical' ? report.critical_percent : report.warn_percent }) }}
          </div>
        </div>
        <div v-if="report.missing.length" class="small text-muted mt-2">
          {{ $t('storage.missing', { names: report.missing.map(f => $t('storage.folder.' + f)).join(', ') }) }}
        </div>
      </div>

      <div class="card shadow-sm p-3">
        <h6 class="mb-2"><i class="fa fa-pie-chart" /> {{ $t('storage.usage') }}</h6>
        <table class="table table-sm align-middle mb-1">
          <tbody>
            <tr v-for="row in rows" :key="row.key">
              <td>
                <div>{{ $t('storage.kind.' + row.key) }}</div>
                <div class="small text-muted">{{ $t('storage.where.' + row.key) }}</div>
              </td>
              <td class="text-end text-muted small text-nowrap">{{ $t('storage.files', { n: row.files.toLocaleString() }) }}</td>
              <td class="text-end fw-semibold text-nowrap">{{ size(row.bytes) }}</td>
            </tr>
          </tbody>
        </table>
        <div class="small text-muted">{{ $t('storage.note') }}</div>
      </div>
    </template>
  </div>
</template>

<script>
import axios from "axios";
import { formatSize } from "@/libs/formatSize";

/** Admin panel: how full the disks are, and what exports, training results and backups take. */
export default {
  name: "StoragePanel",
  data() {
    return { report: null, loading: false, error: "" };
  },
  computed: {
    rows() {
      const usage = this.report.usage || {};
      return ["exports", "training", "trained_models", "backups"]
        .filter(key => usage[key])
        .map(key => ({ key, ...usage[key] }));
    }
  },
  created() {
    this.load(false);
  },
  methods: {
    size: formatSize,
    barClass(level) {
      return { ok: "bg-success", warning: "bg-warning", critical: "bg-danger" }[level];
    },
    load(refresh) {
      this.loading = true;
      axios
        .get("/api/admin/storage", { params: refresh ? { refresh: 1 } : {} })
        .then(r => {
          this.report = r.data;
          this.error = "";
        })
        .catch(e => {
          const data = (e.response && e.response.data) || {};
          this.error = data.message || String(e);
        })
        .finally(() => (this.loading = false));
    }
  }
};
</script>

<style scoped>
.disk + .disk {
  margin-top: 14px;
}
.folder {
  display: inline-block;
  background: var(--ca-surface);
  color: var(--ca-text);
  border-radius: 4px;
  padding: 0 6px;
  margin-right: 4px;
}
.progress {
  height: 10px;
  border-radius: 999px;
}
.level-warning {
  color: #c47f00;
}
.level-critical {
  color: #d63a3a;
}
</style>
