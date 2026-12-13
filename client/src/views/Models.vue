<template>
  <div>
    <div style="padding-top: 55px" />
    <div class="models-page" style="overflow: auto; height: calc(var(--vh) - 55px)">
      <div class="page-container py-4">
        <div class="d-flex align-items-start flex-wrap gap-2 mb-3 ca-page-head">
          <div class="me-auto">
            <h3 class="mb-1 fw-semibold"><i class="fa fa-cubes text-primary" /> {{ $t('models.title') }}</h3>
            <div class="text-muted small">{{ $t('models.subtitle') }}</div>
          </div>
          <button v-if="data && data.installed && data.can_manage" type="button" class="btn btn-sm"
                  :class="showAdd ? 'btn-secondary' : 'btn-primary'" @click="showAdd = !showAdd">
            <i class="fa" :class="showAdd ? 'fa-times' : 'fa-plus'" /> {{ showAdd ? $t('models.closeAdd') : $t('models.add') }}
          </button>
          <button type="button" class="btn btn-sm btn-outline-secondary" :disabled="loading" :title="$t('trash.refresh')" @click="load">
            <i class="fa fa-refresh" :class="{ 'fa-spin': loading }" />
          </button>
        </div>

        <div v-if="data && !data.installed" class="alert alert-warning">{{ $t('modelRun.notInstalled') }}</div>

        <template v-if="data && data.installed">
          <!-- server at a glance -->
          <div class="stats mb-3">
            <div class="stat">
              <div class="stat-icon" :class="isGpu ? 'gpu' : 'cpu'"><i class="fa" :class="isGpu ? 'fa-bolt' : 'fa-microchip'" /></div>
              <div class="min-w-0">
                <div class="stat-label">{{ $t('models.device') }}</div>
                <div class="stat-value text-truncate" :title="data.device">{{ data.device }}</div>
              </div>
            </div>
            <div class="stat">
              <div class="stat-icon" :class="data.sam && data.sam.available ? 'ok' : 'off'"><i class="fa fa-magic" /></div>
              <div class="min-w-0">
                <div class="stat-label">{{ $t('models.sam') }}</div>
                <div class="stat-value text-truncate">
                  <template v-if="data.sam && data.sam.available">{{ data.sam.checkpoint }}</template>
                  <span v-else class="text-muted fw-normal">{{ $t('models.samOff') }}</span>
                </div>
              </div>
            </div>
            <div class="stat">
              <div class="stat-icon models"><i class="fa fa-cubes" /></div>
              <div>
                <div class="stat-label">{{ $t('models.count') }}</div>
                <div class="stat-value">{{ enabledCount }} <span class="text-muted fw-normal">/ {{ data.models.length }} {{ $t('models.on') }}</span></div>
              </div>
            </div>
            <div class="stat">
              <div class="stat-icon made"><i class="fa fa-object-group" /></div>
              <div>
                <div class="stat-label">{{ $t('models.madeTotal') }}</div>
                <div class="stat-value">{{ totals.annotations.toLocaleString() }}
                  <span class="text-muted fw-normal small">· {{ $t('models.runs', { n: totals.runs }) }}</span>
                </div>
              </div>
            </div>
          </div>

          <!-- add a model: upload, or one of MediaPipe's -->
          <div v-if="showAdd && data.can_manage" class="card add-panel mb-3">
            <div class="card-header bg-white pb-0 border-0">
              <ul class="nav nav-tabs">
                <li class="nav-item">
                  <a href="#" class="nav-link" :class="{ active: addTab === 'upload' }" @click.prevent="addTab = 'upload'">
                    <i class="fa fa-upload" /> {{ $t('models.uploadTab') }}
                  </a>
                </li>
                <li v-if="catalog" class="nav-item">
                  <a href="#" class="nav-link" :class="{ active: addTab === 'official' }" @click.prevent="addTab = 'official'">
                    <span class="mp-dot" /> {{ $t('models.mediapipe.title') }}
                  </a>
                </li>
              </ul>
            </div>
            <div class="card-body">
              <template v-if="addTab === 'upload'">
                <label
                  class="drop-zone"
                  :class="{ over: dragOver, chosen: file }"
                  @dragover.prevent="dragOver = true"
                  @dragleave.prevent="dragOver = false"
                  @drop.prevent="onDrop"
                >
                  <input ref="file" type="file" accept=".pt,.task,.tflite" class="d-none" :disabled="uploading" @change="e => (file = e.target.files[0] || null)" />
                  <i class="fa fa-cloud-upload fa-2x mb-1" />
                  <div v-if="file" class="fw-semibold text-break">{{ file.name }} <span class="text-muted fw-normal">({{ size(file.size) }})</span></div>
                  <div v-else>{{ $t('models.dropHere') }}</div>
                  <div class="small text-muted">.pt (YOLO) · .task / .tflite (MediaPipe)</div>
                </label>
                <div class="d-flex align-items-center gap-2 mt-2">
                  <div class="form-text m-0 me-auto">{{ $t('modelRun.uploadHint') }}</div>
                  <button type="button" class="btn btn-primary text-nowrap" :disabled="!file || uploading" @click="upload">
                    <i class="fa" :class="uploading ? 'fa-spinner fa-spin' : 'fa-upload'" />
                    {{ uploading ? `${uploadProgress}%` : $t('modelRun.upload') }}
                  </button>
                </div>
              </template>

              <template v-else-if="catalog">
                <div class="form-text mt-0 mb-2">{{ $t('models.mediapipe.hint') }}</div>
                <div v-if="!catalog.installed" class="alert alert-warning small mb-0">{{ $t('models.mediapipe.notInstalled') }}</div>
                <div v-for="group in catalogGroups" v-else :key="group.task" class="mb-3">
                  <div class="small text-muted fw-semibold mb-1">{{ $t('models.mediapipe.task.' + group.task) }}</div>
                  <div class="catalog-grid">
                    <div v-for="c in group.models" :key="c.key" class="catalog-item">
                      <div class="min-w-0 me-auto">
                        <div class="fw-semibold text-truncate">{{ c.key }}</div>
                        <div class="small text-muted">{{ $t('models.mediapipe.about.' + c.key) }} · {{ c.size_mb }} MB</div>
                      </div>
                      <span v-if="c.added" class="small text-success text-nowrap"><i class="fa fa-check" /> {{ $t('models.mediapipe.added') }}</span>
                      <button v-else type="button" class="btn btn-sm btn-outline-primary text-nowrap" :disabled="!!installing" @click="install(c)">
                        <i class="fa" :class="installing === c.key ? 'fa-spinner fa-spin' : 'fa-download'" />
                        {{ installing === c.key ? $t('models.mediapipe.adding') : $t('models.mediapipe.add') }}
                      </button>
                    </div>
                  </div>
                </div>
              </template>
            </div>
          </div>
          <div v-if="!data.can_manage" class="alert alert-light border small">{{ $t('models.readOnly') }}</div>

          <!-- search and filters -->
          <div v-if="data.models.length" class="toolbar mb-3">
            <div class="search">
              <i class="fa fa-search" />
              <input v-model.trim="search" type="search" class="form-control form-control-sm" :placeholder="$t('models.search')" />
            </div>
            <div class="chips">
              <button v-for="f in taskFilters" :key="f.key" type="button" class="chip" :class="{ active: taskFilter === f.key }" @click="taskFilter = f.key">
                <i v-if="f.icon" class="fa" :class="f.icon" /> {{ f.label }} <span class="count">{{ f.count }}</span>
              </button>
            </div>
            <div v-if="sourceFilters.length" class="chips">
              <button v-for="f in sourceFilters" :key="f.key" type="button" class="chip" :class="{ active: sourceFilter === f.key }"
                      @click="sourceFilter = sourceFilter === f.key ? 'all' : f.key">
                {{ f.label }} <span class="count">{{ f.count }}</span>
              </button>
            </div>
          </div>

          <div v-if="!data.models.length" class="empty">
            <i class="fa fa-cubes fa-3x d-block mb-2" />{{ $t('models.none') }}
            <div v-if="data.can_manage" class="mt-2">
              <button type="button" class="btn btn-sm btn-primary" @click="showAdd = true"><i class="fa fa-plus" /> {{ $t('models.add') }}</button>
            </div>
          </div>
          <div v-else-if="!shown.length" class="empty"><i class="fa fa-search fa-2x d-block mb-2" />{{ $t('models.noMatch') }}</div>

          <!-- the models -->
          <div class="model-grid">
            <div v-for="m in shown" :key="m.name" class="model-card" :class="{ off: !m.enabled, editing: !!editing[m.name] }">
              <div class="d-flex align-items-start gap-2">
                <div class="task-icon" :style="{ background: look(m).bg, color: look(m).fg }" :title="taskLabel(m.task)">
                  <i class="fa" :class="look(m).icon" />
                </div>
                <div class="min-w-0 flex-grow-1">
                  <div class="title text-truncate" :title="m.display_name || m.name">{{ title(m) }}</div>
                  <div class="path text-truncate" :title="m.name"><i class="fa fa-file-o" /> {{ m.name }}</div>
                </div>
                <label v-if="data.can_manage" class="form-check form-switch m-0 d-flex align-items-center gap-1 switch">
                  <input class="form-check-input m-0" type="checkbox" :checked="m.enabled" :disabled="busy[m.name]" @change="save(m, { enabled: $event.target.checked })" />
                  <span class="small" :class="m.enabled ? 'text-success' : 'text-muted'">{{ m.enabled ? $t('models.on') : $t('models.off') }}</span>
                </label>
                <span v-else-if="!m.enabled" class="badge text-bg-secondary">{{ $t('models.off') }}</span>
              </div>

              <div class="d-flex flex-wrap gap-1 mt-2">
                <span class="tag" :style="{ background: look(m).bg, color: look(m).fg }">{{ taskLabel(m.task) }}</span>
                <span class="tag" :class="m.framework === 'mediapipe' ? 'tag-mp' : 'tag-yolo'">{{ m.framework === 'mediapipe' ? 'MediaPipe' : 'YOLO' }}</span>
                <span v-if="m.kpt_shape" class="tag tag-plain">{{ $t('models.points', { n: m.kpt_shape[0] }) }}</span>
                <span v-if="m.size" class="tag tag-plain">{{ size(m.size) }}</span>
                <span v-if="m.default_conf != null" class="tag tag-plain" :title="$t('models.defaultConf')"><i class="fa fa-sliders" /> {{ m.default_conf.toFixed(2) }}</span>
              </div>

              <div v-if="m.error" class="small text-danger mt-2"><i class="fa fa-exclamation-triangle" /> {{ $t('modelRun.cannotLoad') }}: {{ m.error }}</div>
              <div v-if="m.note && !editing[m.name]" class="note mt-2">{{ m.note }}</div>

              <!-- classes -->
              <div v-if="m.classes && m.classes.length" class="classes mt-2">
                <span v-for="c in (showAll[m.name] ? m.classes : m.classes.slice(0, 8))" :key="c" class="cls">{{ c }}</span>
                <a v-if="m.classes.length > 8" href="#" class="small" @click.prevent="showAll = { ...showAll, [m.name]: !showAll[m.name] }">
                  {{ showAll[m.name] ? $t('trash.hideItems') : `+${m.classes.length - 8}` }}
                </a>
              </div>

              <!-- edit -->
              <div v-if="editing[m.name]" class="edit-box mt-2">
                <label class="form-label small mb-0">{{ $t('models.displayName') }}</label>
                <input v-model="editing[m.name].display_name" class="form-control form-control-sm mb-2" :placeholder="m.name" />
                <label class="form-label small mb-0">
                  {{ $t('models.defaultConf') }}:
                  <strong>{{ editing[m.name].default_conf == null ? $t('models.notSet') : Number(editing[m.name].default_conf).toFixed(2) }}</strong>
                  <a v-if="editing[m.name].default_conf != null" href="#" class="ms-1" @click.prevent="editing[m.name].default_conf = null">{{ $t('models.clear') }}</a>
                </label>
                <input
                  type="range" class="form-range" min="0.05" max="0.95" step="0.05"
                  :value="editing[m.name].default_conf == null ? 0.25 : editing[m.name].default_conf"
                  @input="editing[m.name].default_conf = Number($event.target.value)"
                />
                <label class="form-label small mb-0">{{ $t('models.note') }}</label>
                <textarea v-model="editing[m.name].note" class="form-control form-control-sm" rows="2" :placeholder="$t('models.notePlaceholder')" />
                <div class="d-flex gap-2 mt-2">
                  <button type="button" class="btn btn-sm btn-primary" :disabled="busy[m.name]" @click="save(m, editing[m.name], true)">{{ $t('models.save') }}</button>
                  <button type="button" class="btn btn-sm btn-link" @click="toggleEdit(m)">{{ $t('review.cancel') }}</button>
                </div>
              </div>

              <!-- usage and actions -->
              <div class="card-foot mt-auto">
                <div class="usage small">
                  <template v-if="m.usage && m.usage.runs">
                    <span :title="$t('models.runs', { n: m.usage.runs })"><i class="fa fa-play" /> {{ m.usage.runs }}</span>
                    <span :title="$t('models.made', { n: m.usage.annotations.toLocaleString() })"><i class="fa fa-object-group" /> {{ m.usage.annotations.toLocaleString() }}</span>
                    <span class="text-truncate" :title="$t('models.lastUsed', { time: when(m.usage.last_used), user: m.usage.last_user || '?' })">
                      <i class="fa fa-clock-o" /> {{ ago(m.usage.last_used) }}
                    </span>
                  </template>
                  <span v-else class="text-muted">{{ $t('models.neverUsed') }}</span>
                </div>
                <div v-if="data.can_manage" class="actions">
                  <button type="button" class="btn btn-sm btn-light" :title="$t('models.edit')" @click="toggleEdit(m)"><i class="fa fa-pencil" /></button>
                  <a class="btn btn-sm btn-light" :href="`${modelUrl(m.name)}/download`" :title="$t('models.download')"><i class="fa fa-download" /></a>
                  <button type="button" class="btn btn-sm btn-light text-danger" :title="$t('models.remove')" @click="remove(m)"><i class="fa fa-trash-o" /></button>
                </div>
              </div>
              <div class="added small text-muted">
                <template v-if="m.uploaded_by">{{ $t('models.uploadedBy', { user: m.uploaded_by, time: when(m.uploaded_at) }) }}</template>
                <template v-else-if="m.modified">{{ $t('models.fileDate', { time: when(new Date(m.modified * 1000).toISOString()) }) }}</template>
              </div>
            </div>
          </div>
        </template>

        <div v-if="!data" class="text-muted"><i class="fa fa-spinner fa-spin" /></div>
      </div>
    </div>
  </div>
</template>

<script>
import axios from "axios";

// how each kind of model looks: icon and colours (tag background / text)
const TASK_LOOK = {
  detect: { icon: "fa-square-o", bg: "var(--ca-info-bg)", fg: "var(--ca-info-text)" },
  obb: { icon: "fa-clone", bg: "var(--ca-purple-bg)", fg: "var(--ca-purple-text)" },
  segment: { icon: "fa-object-ungroup", bg: "var(--ca-success-bg)", fg: "var(--ca-success-text)" },
  pose: { icon: "fa-street-view", bg: "var(--ca-warning-bg)", fg: "var(--ca-warning-text)" },
  classify: { icon: "fa-tag", bg: "var(--ca-surface)", fg: "var(--ca-text)" },
  other: { icon: "fa-cube", bg: "var(--ca-surface)", fg: "var(--ca-text)" }
};

/** Uploaded YOLO / MediaPipe models: on / off, name, note, default confidence, usage, upload, download, delete. */
export default {
  name: "Models",
  data() {
    return {
      data: null, loading: false, file: null, uploading: false, uploadProgress: 0, editing: {}, busy: {}, showAll: {},
      // MediaPipe's official models (admins can add them from here)
      catalog: null, installing: null,
      showAdd: false, addTab: "upload", dragOver: false,
      search: "", taskFilter: "all", sourceFilter: "all"
    };
  },
  computed: {
    enabledCount() {
      return this.data ? this.data.models.filter(m => m.enabled).length : 0;
    },
    isGpu() {
      return String((this.data && this.data.device) || "").startsWith("cuda");
    },
    totals() {
      const models = (this.data && this.data.models) || [];
      return {
        runs: models.reduce((n, m) => n + ((m.usage && m.usage.runs) || 0), 0),
        annotations: models.reduce((n, m) => n + ((m.usage && m.usage.annotations) || 0), 0)
      };
    },
    taskFilters() {
      const models = (this.data && this.data.models) || [];
      const tasks = [...new Set(models.map(m => m.task).filter(Boolean))];
      return [{ key: "all", label: this.$t("models.filterAll"), count: models.length },
        ...tasks.map(t => ({ key: t, label: this.taskLabel(t), icon: TASK_LOOK[t] && TASK_LOOK[t].icon,
          count: models.filter(m => m.task === t).length }))];
    },
    sourceFilters() {
      const models = (this.data && this.data.models) || [];
      const mp = models.filter(m => m.framework === "mediapipe").length;
      const off = models.filter(m => !m.enabled).length;
      // toggles next to the task chips: click again to show everything
      const out = [];
      if (mp && mp < models.length) {
        out.push({ key: "yolo", label: "YOLO", count: models.length - mp }, { key: "mediapipe", label: "MediaPipe", count: mp });
      }
      if (off) out.push({ key: "off", label: this.$t("models.off"), count: off });
      return out;
    },
    shown() {
      const q = this.search.toLowerCase();
      return ((this.data && this.data.models) || []).filter(m => {
        if (this.taskFilter !== "all" && m.task !== this.taskFilter) return false;
        if (this.sourceFilter === "mediapipe" && m.framework !== "mediapipe") return false;
        if (this.sourceFilter === "yolo" && m.framework === "mediapipe") return false;
        if (this.sourceFilter === "off" && m.enabled) return false;
        if (!q) return true;
        return [m.name, m.display_name, m.note, ...(m.classes || [])].some(v => String(v || "").toLowerCase().includes(q));
      });
    },
    catalogGroups() {
      const groups = [];
      for (const c of (this.catalog && this.catalog.models) || []) {
        let group = groups.find(g => g.task === c.task);
        if (!group) groups.push((group = { task: c.task, models: [] }));
        group.models.push(c);
      }
      return groups;
    }
  },
  created() {
    // #/models?add=1 (or add=official) opens "Add a model" at once
    const add = this.$route && this.$route.query.add;
    if (add) {
      this.showAdd = true;
      this.addTab = add === "official" ? "official" : "upload";
    }
    this.load();
  },
  methods: {
    /** a model's API path: "trained/x.pt" keeps its "/" (an encoded %2F
     *  is refused by many reverse proxies: 404) */
    modelUrl(name) {
      return "/api/model/yolo/model/" + name.split("/").map(encodeURIComponent).join("/");
    },
    load() {
      this.loading = true;
      return axios
        .get("/api/model/yolo", { params: { all: 1 } })
        .then(r => {
          this.data = r.data;
          if (r.data.can_manage) return this.loadCatalog();
        })
        .finally(() => (this.loading = false));
    },
    loadCatalog() {
      return axios
        .get("/api/model/mediapipe/catalog")
        .then(r => (this.catalog = r.data))
        .catch(() => (this.catalog = null));
    },
    async install(c) {
      if (this.installing) return;
      this.installing = c.key;
      try {
        const r = await axios.post(`/api/model/mediapipe/install/${encodeURIComponent(c.key)}`);
        this.$toastr.success(this.$t("modelRun.uploaded", { name: r.data.model.name }));
        await this.load();
      } catch (error) {
        const data = (error.response && error.response.data) || {};
        this.$toastr.error(data.message || String(error), c.key);
      } finally {
        this.installing = null;
      }
    },
    /** the display name, else the file name without folder and extension */
    title(m) {
      if (m.display_name) return m.display_name;
      const base = String(m.name).split("/").pop();
      return base.replace(/\.(pt|task|tflite)$/i, "");
    },
    look(m) {
      return TASK_LOOK[m.task] || TASK_LOOK.other;
    },
    ago(iso) {
      if (!iso) return "-";
      const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
      if (minutes < 60) return this.$t("models.ago.minutes", { n: Math.max(minutes, 1) });
      if (minutes < 60 * 48) return this.$t("models.ago.hours", { n: Math.round(minutes / 60) });
      return this.$t("models.ago.days", { n: Math.round(minutes / 1440) });
    },
    onDrop(e) {
      this.dragOver = false;
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) this.file = f;
    },
    taskLabel(task) {
      const key = "modelRun.task." + task;
      return this.$te(key) ? this.$t(key) : task;
    },
    size(bytes) {
      const mb = bytes / 1024 / 1024;
      return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(1)} MB`;
    },
    when(iso) {
      if (!iso) return "-";
      const d = new Date(iso);
      const pad = n => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    },
    toggleEdit(m) {
      const next = { ...this.editing };
      if (next[m.name]) delete next[m.name];
      else next[m.name] = { display_name: m.display_name, note: m.note, default_conf: m.default_conf };
      this.editing = next;
    },
    async save(m, changes, closeEditor = false) {
      this.busy = { ...this.busy, [m.name]: true };
      try {
        const r = await axios.put(this.modelUrl(m.name), changes);
        Object.assign(m, r.data.model);
        if (closeEditor) this.toggleEdit(m);
        this.$toastr.success(this.$t("models.saved", { name: m.display_name || m.name }));
      } catch (error) {
        const data = (error.response && error.response.data) || {};
        this.$toastr.error(data.message || String(error));
        await this.load();
      } finally {
        this.busy = { ...this.busy, [m.name]: false };
      }
    },
    async remove(m) {
      if (!confirm(this.$t("modelRun.confirmDelete", { name: m.name }))) return;
      try {
        await axios.delete(this.modelUrl(m.name));
        this.$toastr.success(this.$t("modelRun.deleted", { name: m.name }));
        await this.load();
      } catch (error) {
        const data = (error.response && error.response.data) || {};
        this.$toastr.error(data.message || String(error));
      }
    },
    send(overwrite) {
      const form = new FormData();
      form.append("file", this.file);
      form.append("overwrite", overwrite ? "true" : "false");
      this.uploadProgress = 0;
      return axios.post("/api/model/yolo/upload", form, {
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: e => {
          if (e.total) this.uploadProgress = Math.round((100 * e.loaded) / e.total);
        }
      });
    },
    async upload() {
      if (!this.file || this.uploading) return;
      this.uploading = true;
      try {
        const r = await this.send(false).catch(error => {
          if (!(error.response && error.response.status === 409)) throw error;
          if (!confirm(this.$t("modelRun.confirmOverwrite", { name: this.file.name }))) return null;
          return this.send(true);
        });
        if (!r) return;
        this.$toastr.success(this.$t("modelRun.uploaded", { name: r.data.model.name }));
        this.file = null;
        this.showAdd = false;
        if (this.$refs.file) this.$refs.file.value = "";
        await this.load();
      } catch (error) {
        const data = (error.response && error.response.data) || {};
        this.$toastr.error(data.message || String(error), this.$t("modelRun.uploadModel"));
      } finally {
        this.uploading = false;
      }
    }
  }
};
</script>

<style scoped>
.models-page {
  text-align: left;
  background: var(--ca-surface);
}
.min-w-0 {
  min-width: 0;
}

/* server at a glance */
.stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
}
.stat {
  display: flex;
  align-items: center;
  gap: 12px;
  background: var(--ca-panel);
  border: 1px solid var(--ca-border);
  border-radius: 10px;
  padding: 12px 14px;
}
.stat-icon {
  flex: 0 0 38px;
  height: 38px;
  border-radius: 9px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 17px;
}
.stat-icon.gpu { background: var(--ca-success-bg); color: var(--ca-success-text); }
.stat-icon.cpu { background: var(--ca-surface); color: var(--ca-text); }
.stat-icon.ok { background: var(--ca-purple-bg); color: var(--ca-purple-text); }
.stat-icon.off { background: var(--ca-surface); color: var(--ca-text-muted); }
.stat-icon.models { background: var(--ca-info-bg); color: var(--ca-info-text); }
.stat-icon.made { background: var(--ca-warning-bg); color: var(--ca-warning-text); }
.stat-label {
  font-size: 12px;
  color: var(--ca-text-muted);
}
.stat-value {
  font-weight: 600;
  font-size: 15px;
}
@media (max-width: 480px) {
  .stats {
    grid-template-columns: 1fr 1fr;
  }
  .stat {
    padding: 10px;
    gap: 8px;
  }
  .stat-icon {
    flex-basis: 30px;
    height: 30px;
    font-size: 14px;
  }
}
.switch {
  cursor: pointer;
  white-space: nowrap;
}

/* add a model */
.add-panel {
  border: 1px solid var(--ca-border);
  border-radius: 10px;
  overflow: hidden;
}
.drop-zone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  border: 2px dashed var(--ca-border-strong);
  border-radius: 10px;
  padding: 22px 12px;
  color: var(--ca-text);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.drop-zone:hover,
.drop-zone.over {
  border-color: var(--ca-primary);
  background: var(--ca-primary-soft);
}
.drop-zone.chosen {
  border-style: solid;
  border-color: var(--ca-primary);
}
.mp-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #0dcaf0;
  margin-right: 2px;
}
.catalog-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 8px;
}
.catalog-item {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--ca-border);
  border-radius: 8px;
  padding: 8px 10px;
}

/* search and filters */
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.search {
  position: relative;
  flex: 1 1 220px;
  max-width: 320px;
}
.search .fa {
  position: absolute;
  left: 10px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--ca-text-muted);
}
.search input {
  padding-left: 30px;
  border-radius: 999px;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip {
  border: 1px solid var(--ca-border);
  background: var(--ca-panel);
  border-radius: 999px;
  padding: 3px 11px;
  font-size: 13px;
  color: var(--ca-text);
}
.chip:hover {
  border-color: var(--ca-border-strong);
}
.chip.active {
  background: var(--ca-text);
  border-color: var(--ca-text);
  color: var(--ca-panel);
}
.chip .count {
  opacity: 0.6;
  margin-left: 2px;
}

/* the models */
.model-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 14px;
  align-items: start;
}
.model-card {
  display: flex;
  flex-direction: column;
  background: var(--ca-panel);
  border: 1px solid var(--ca-border);
  border-radius: 12px;
  padding: 14px 14px 10px;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.04);
  transition: box-shadow 0.15s, border-color 0.15s;
}
.model-card:hover {
  border-color: var(--ca-border);
  box-shadow: 0 4px 14px rgba(16, 24, 40, 0.08);
}
.model-card.off {
  background: var(--ca-surface);
}
.model-card.off .title,
.model-card.off .task-icon {
  opacity: 0.55;
}
.task-icon {
  flex: 0 0 40px;
  height: 40px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
}
.title {
  font-weight: 600;
  font-size: 15.5px;
  line-height: 1.25;
}
.path {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  color: var(--ca-text-muted);
}
.tag {
  font-size: 11.5px;
  font-weight: 600;
  border-radius: 6px;
  padding: 2px 7px;
}
.tag-yolo { background: var(--ca-text); color: var(--ca-panel); }
.tag-mp { background: var(--ca-cyan-bg); color: var(--ca-cyan-text); }
.tag-plain { background: var(--ca-surface); color: var(--ca-text); font-weight: 500; }
.tag-off { background: var(--ca-surface); color: var(--ca-text-muted); }
.note {
  white-space: pre-wrap;
  font-size: 13px;
  color: var(--ca-text);
  background: var(--ca-surface);
  border-left: 3px solid var(--ca-primary);
  border-radius: 4px;
  padding: 5px 8px;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.classes {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.cls {
  font-size: 12px;
  border: 1px solid var(--ca-border);
  border-radius: 999px;
  padding: 1px 8px;
  color: var(--ca-text);
  background: var(--ca-panel);
}
.edit-box {
  background: var(--ca-surface);
  border-radius: 8px;
  padding: 10px;
}
.card-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  border-top: 1px solid var(--ca-border);
  margin-top: 12px !important;
  padding-top: 8px;
}
.usage {
  display: flex;
  gap: 12px;
  min-width: 0;
  color: var(--ca-text);
  margin-right: auto;
}
.usage .fa {
  color: var(--ca-text-muted);
}
.actions {
  display: flex;
  gap: 2px;
}
.actions .btn {
  width: 30px;
  padding: 2px 0;
  background: transparent;
  border-color: transparent;
  color: var(--ca-text-muted);
}
.actions .btn:hover {
  background: var(--ca-surface);
  color: var(--ca-text);
}
.actions .btn.text-danger:hover {
  background: var(--ca-danger-bg);
  color: var(--ca-danger-text) !important;
}
.added {
  font-size: 11.5px;
  margin-top: 2px;
}
.empty {
  text-align: center;
  color: var(--ca-text-muted);
  padding: 48px 0;
}
</style>
