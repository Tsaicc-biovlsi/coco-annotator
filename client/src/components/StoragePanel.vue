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

      <div v-if="report.backup" class="card shadow-sm p-3 mb-3">
        <h6 class="mb-2"><i class="fa fa-database" /> {{ $t('storage.backup.title') }}</h6>
        <div v-if="report.backup.at">
          <strong>{{ when(report.backup.at) }}</strong>
          · {{ size(report.backup.bytes) }}
          <span class="small text-muted">({{ report.backup.name }})</span>
        </div>
        <div v-if="late" class="small mt-1 level-critical">
          <i class="fa fa-exclamation-triangle" /> {{ lateText }} {{ $t('storage.backup.why') }}
          <code>sudo docker logs annotator_backup --tail 20</code>
        </div>
        <div v-else-if="report.backup.state === 'unknown'" class="small text-muted">{{ $t('storage.backup.unknown') }}</div>
        <div v-else-if="!report.backup.at" class="small text-muted">{{ $t('storage.backup.none') }}</div>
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

      <div class="card shadow-sm p-3 mt-3">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
          <h6 class="mb-0 me-auto"><i class="fa fa-file-archive-o" /> {{ $t('storage.exports.title') }}</h6>
          <span v-if="picked.count" class="small text-muted">{{ $t('storage.exports.selected', { n: picked.count, size: size(picked.bytes) }) }}</span>
          <button type="button" class="btn btn-sm btn-danger" :disabled="!picked.count || deleting" @click="deleteChosen">
            <i class="fa" :class="deleting ? 'fa-spinner fa-spin' : 'fa-trash-o'" /> {{ $t('storage.exports.delete') }}
          </button>
        </div>
        <div v-if="exports === null" class="text-muted small"><i class="fa fa-spinner fa-spin" /> {{ $t('storage.measuring') }}</div>
        <div v-else-if="!exports.length" class="text-muted small">{{ $t('storage.exports.none') }}</div>
        <div v-else class="table-responsive export-list">
          <table class="table table-sm table-hover align-middle mb-1">
            <thead>
              <tr>
                <th class="check">
                  <input type="checkbox" class="form-check-input" :checked="allChosen" :disabled="!selectable.length"
                    :title="$t('storage.exports.selectAll')" :aria-label="$t('storage.exports.selectAll')" @change="toggleAll" />
                </th>
                <th v-for="column in columns" :key="column.key" :class="column.class" class="sortable" @click="sortBy(column.key)">
                  {{ $t('storage.exports.' + column.label) }}
                  <i v-if="sort.key === column.key" class="fa" :class="sort.descending ? 'fa-caret-down' : 'fa-caret-up'" />
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in sorted" :key="row.id" :class="{ 'table-active': selected.includes(row.id) }">
                <td class="check">
                  <input type="checkbox" class="form-check-input" :value="row.id" v-model="selected" :disabled="used(row)"
                    :title="used(row) ? $t('storage.exports.inUseHint') : ''" :aria-label="'#' + row.id" />
                </td>
                <td>
                  <RouterLink v-if="row.dataset" :to="'/dataset/' + row.dataset_id">{{ row.dataset }}</RouterLink>
                  <span v-else class="text-muted">{{ $t('storage.exports.datasetGone') }}</span>
                  <span class="text-muted small"> #{{ row.id }}</span>
                </td>
                <td>{{ row.kind }}</td>
                <td class="text-end text-nowrap">
                  <span v-if="row.bytes != null" class="fw-semibold">{{ size(row.bytes) }}</span>
                  <span v-else class="text-muted small">{{ $t('storage.exports.fileGone') }}</span>
                </td>
                <td class="text-nowrap small">{{ when(row.created_at) }}</td>
                <td class="small">
                  <span v-if="row.running" class="badge text-bg-danger">{{ $t('storage.exports.running') }}</span>
                  <span v-else-if="row.queued" class="badge text-bg-warning">{{ $t('storage.exports.queued') }}</span>
                  <span v-else class="text-muted" :title="row.trainings ? $t('storage.exports.trainings', { n: row.trainings }) : ''">
                    {{ $t('storage.exports.free') }}<template v-if="row.trainings"> ({{ row.trainings }})</template>
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </div>
</template>

<script>
import axios from "axios";
import { backupLate, backupText } from "@/libs/backupState";
import { formatSize } from "@/libs/formatSize";
import { inUse, sortRows, chosen } from "@/libs/exportRows";

/** Admin panel: how full the disks are, and what exports, training results and backups take. */
export default {
  name: "StoragePanel",
  data() {
    return {
      report: null, loading: false, error: "",
      // every export file (null: not loaded yet), the ones ticked, the order
      exports: null, selected: [], deleting: false,
      sort: { key: "bytes", descending: true },
      columns: [
        { key: "dataset", label: "dataset", class: "" },
        { key: "kind", label: "kind", class: "" },
        { key: "bytes", label: "size", class: "text-end" },
        { key: "created", label: "created", class: "" },
        { key: "use", label: "use", class: "" }
      ]
    };
  },
  computed: {
    late() {
      return backupLate(this.report.backup);
    },
    lateText() {
      return backupText(this.report.backup, this.$t);
    },
    rows() {
      const usage = this.report.usage || {};
      return ["exports", "training", "trained_models", "backups"]
        .filter(key => usage[key])
        .map(key => ({ key, ...usage[key] }));
    },
    sorted() {
      return sortRows(this.exports || [], this.sort.key, this.sort.descending);
    },
    selectable() {
      return (this.exports || []).filter(row => !inUse(row));
    },
    picked() {
      return chosen(this.exports || [], this.selected);
    },
    allChosen() {
      return this.selectable.length > 0 && this.picked.count === this.selectable.length;
    }
  },
  created() {
    this.load(false);
    this.loadExports();
  },
  methods: {
    size: formatSize,
    barClass(level) {
      return { ok: "bg-success", warning: "bg-warning", critical: "bg-danger" }[level];
    },
    used: inUse,
    when(iso) {
      return iso ? new Date(iso).toLocaleString() : "";
    },
    sortBy(key) {
      // the same column again: the other way round; sizes and dates start with the largest / newest
      if (this.sort.key === key) this.sort.descending = !this.sort.descending;
      else this.sort = { key, descending: key === "bytes" || key === "created" || key === "use" };
    },
    toggleAll() {
      this.selected = this.allChosen ? [] : this.selectable.map(row => row.id);
    },
    loadExports() {
      return axios
        .get("/api/admin/storage/exports")
        .then(r => {
          this.exports = r.data.exports || [];
          // (what was ticked and is gone, or is in use now, is no longer ticked)
          this.selected = chosen(this.exports, this.selected).ids;
        })
        .catch(e => {
          const data = (e.response && e.response.data) || {};
          this.$toastr.error(data.message || String(e));
          if (this.exports === null) this.exports = [];
        });
    },
    /** Nothing is deleted without being asked once more. */
    deleteChosen() {
      const picked = this.picked;
      if (!picked.count || this.deleting) return;
      if (!window.confirm(this.$t("storage.exports.confirm", { n: picked.count, size: formatSize(picked.bytes) }))) return;
      this.deleting = true;
      axios
        .post("/api/admin/storage/exports/delete", { ids: picked.ids })
        .then(r => {
          const done = r.data || {};
          if ((done.deleted || []).length) {
            this.$toastr.success(this.$t("storage.exports.deleted", { n: done.deleted.length, size: formatSize(done.bytes || 0) }));
          }
          if ((done.skipped || []).length) {
            this.$toastr.warning(this.$t("storage.exports.skipped", { n: done.skipped.length }));
          }
        })
        .catch(e => {
          const data = (e.response && e.response.data) || {};
          this.$toastr.error(data.message || String(e));
        })
        .finally(() => {
          this.deleting = false;
          this.loadExports();
          this.load(false);
        });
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
.export-list {
  max-height: 480px;
  overflow-y: auto;
}
.export-list thead th {
  position: sticky;
  top: 0;
  background: var(--ca-panel, var(--bs-body-bg));
  white-space: nowrap;
}
.sortable {
  cursor: pointer;
  user-select: none;
}
.check {
  width: 28px;
}
.level-warning {
  color: #c47f00;
}
.level-critical {
  color: #d63a3a;
}
</style>
