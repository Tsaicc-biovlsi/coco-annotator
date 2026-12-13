<template>
  <div>
    <div style="padding-top: 55px" />
    <div class="eval-page" style="overflow: auto; height: calc(var(--vh) - 55px)">
      <div class="page-container py-4">
        <div class="d-flex align-items-start flex-wrap gap-2 mb-3">
          <div class="me-auto min-w-0">
            <h3 class="mb-1 fw-semibold"><i class="fa fa-check-square-o text-primary" /> {{ $t('trainEval.title') }}</h3>
            <div class="text-muted small">{{ $t('trainEval.subtitle') }}</div>
          </div>
          <RouterLink :to="{ name: 'train' }" class="btn btn-sm btn-outline-secondary">
            <i class="fa fa-arrow-left" /> {{ $t('trainEval.back') }}
          </RouterLink>
        </div>

        <div v-if="loading" class="text-muted"><i class="fa fa-spinner fa-spin" /></div>
        <div v-else-if="denied" class="alert alert-warning">{{ denied }}</div>

        <template v-else>
          <div v-if="!trainer.alive" class="note danger mb-3"><i class="fa fa-exclamation-triangle" /> <div>{{ $t('trainEval.trainerDown') }}</div></div>
          <div v-else-if="trainer.training" class="note warn mb-3"><i class="fa fa-clock-o" /> <div>{{ $t('trainEval.trainerBusy') }}</div></div>

          <section class="panel mb-3">
            <div class="panel-head"><span class="step">1</span> {{ $t('trainEval.pickRuns') }}</div>
            <div v-if="!runs.length" class="text-muted small">{{ $t('trainEval.noRuns') }}</div>
            <template v-else>
              <div class="run-list">
                <label v-for="r in runs" :key="r.id" class="run-item" :class="{ off: runDisabled(r), on: selected.includes(r.id) }">
                  <input v-model="selected" type="checkbox" class="form-check-input" :value="r.id" :disabled="runDisabled(r)" />
                  <span class="min-w-0">
                    <b>#{{ r.id }} {{ r.name }}</b>
                    <span class="text-muted small"> · {{ r.task }} · {{ r.label }} · {{ r.dataset_names.join(' + ') }}<template v-if="r.ended_at"> · {{ r.ended_at.slice(0, 10) }}</template></span>
                  </span>
                </label>
              </div>
              <div class="option-help">{{ selected.length > 1 ? $t('trainEval.commonHint', { n: selected.length }) : $t('trainEval.pickRunsHint') }}</div>
              <div v-if="run" class="mt-3">
                <div class="option-label">{{ $t('trainEval.weights') }}</div>
                <div class="btn-group btn-group-sm" role="group">
                  <template v-for="w in commonWeights" :key="w">
                    <input :id="`evalWeights${w}`" v-model="weights" type="radio" :value="w" class="btn-check" />
                    <label class="btn btn-outline-primary" :for="`evalWeights${w}`">{{ weightLabel(w) }}</label>
                  </template>
                </div>
                <div class="option-help">{{ weights === 'last' ? $t('trainEval.weightsLast') : $t('trainEval.weightsBest') }}</div>
              </div>
            </template>
          </section>

          <section class="panel mb-3">
            <div class="panel-head"><span class="step">2</span> {{ $t('trainEval.pickExport') }}</div>
            <div v-if="run && !taskExports.length" class="text-muted small">{{ $t('trainEval.noExports', { task: run.task }) }}</div>
            <template v-else-if="run">
              <select v-model.number="exportId" class="form-select form-select-sm">
                <option v-for="e in taskExports" :key="e.id" :value="e.id">{{ exportLabel(e) }}</option>
              </select>
              <div v-if="chosenExport" class="mt-3">
                <div class="option-label">{{ $t('trainEval.part') }}</div>
                <div class="btn-group btn-group-sm" role="group">
                  <template v-for="(n, part) in chosenExport.parts" :key="part">
                    <input :id="`evalPart${part}`" v-model="split" type="radio" :value="part" class="btn-check" />
                    <label class="btn btn-outline-primary" :for="`evalPart${part}`">{{ part }}（{{ n.toLocaleString() }}）</label>
                  </template>
                </div>
              </div>

              <template v-if="preview">
                <div v-if="preview.seen" class="note warn mt-3">
                  <i class="fa fa-exclamation-triangle" />
                  <div>
                    {{ $t(selected.length > 1 ? 'trainEval.seenWarningAny' : 'trainEval.seenWarning', { seen: preview.seen.toLocaleString(), images: preview.images.toLocaleString(), pct: Math.round(100 * preview.seen / preview.images) }) }}
                    <div v-if="selected.length > 1" class="per-run">
                      <div v-for="r in preview.per_run" :key="r.run_id">#{{ r.run_id }} {{ r.name }}：{{ r.known ? $t('trainEval.imagesN', { n: r.seen.toLocaleString() }) : $t('trainEval.unknown') }}</div>
                    </div>
                    <div class="form-check form-switch mt-1 mb-0">
                      <input id="evalExclude" v-model="excludeSeen" type="checkbox" class="form-check-input" role="switch" :disabled="!preview.known || preview.seen >= preview.images" />
                      <label class="form-check-label" for="evalExclude">
                        {{ preview.seen >= preview.images ? $t('trainEval.allSeen') : $t(selected.length > 1 ? 'trainEval.excludeAny' : 'trainEval.exclude', { n: (preview.images - preview.seen).toLocaleString() }) }}
                      </label>
                    </div>
                  </div>
                </div>
                <div v-else-if="preview.known" class="note ok mt-3"><i class="fa fa-check-circle" /> <div>{{ $t('trainEval.noneSeen') }}</div></div>
                <div v-if="!preview.known" class="note mt-3"><i class="fa fa-question-circle" /> <div>{{ $t('trainEval.seenUnknown') }}</div></div>

                <div v-for="r in selectionWarnings" :key="r.run_id" class="note warn mt-2">
                  <i class="fa fa-balance-scale" />
                  <div>{{ $t('trainEval.selectionWarning', { id: r.run_id, n: r.selection.toLocaleString(), total: preview.evaluated.toLocaleString() }) }}</div>
                </div>
                <div v-if="preview.earlier_test_runs" class="note warn mt-2">
                  <i class="fa fa-history" /> <div>{{ $t('trainEval.testUsedBefore', { n: preview.earlier_test_runs }) }}</div>
                </div>

                <details class="mt-3">
                  <summary class="fw-semibold small">{{ $t('trainEval.composition', { n: preview.evaluated.toLocaleString() }) }}</summary>
                  <EvalComposition :composition="preview.composition" class="mt-2" />
                </details>
              </template>

              <div class="settings mt-3">
                <div>
                  <label class="option-label d-block" for="evalImgsz">{{ $t('trainEval.imgsz') }}</label>
                  <input id="evalImgsz" v-model.number="imgsz" type="number" min="32" max="2048" step="32" class="form-control form-control-sm" />
                </div>
                <div>
                  <label class="option-label d-block" for="evalBatch">{{ $t('trainEval.batch') }}</label>
                  <input id="evalBatch" v-model.number="batch" type="number" min="1" max="512" class="form-control form-control-sm" />
                </div>
              </div>
              <div class="option-help">{{ $t('trainEval.settingsHint') }}</div>
            </template>
          </section>

          <div class="run-bar mb-4">
            <button type="button" class="btn btn-primary px-4" :disabled="!canStart || starting" @click="start">
              <i class="fa" :class="starting ? 'fa-spinner fa-spin' : 'fa-play'" /> {{ $t('trainEval.start') }}
            </button>
          </div>

          <EvalCompare v-if="comparing.length >= 2" :evaluations="comparing" class="mb-3" @close="compare = []" />

          <h5 class="fw-semibold mb-2">{{ $t('trainEval.history') }} <span class="text-muted fw-normal small">{{ $t('trainEval.compareHint') }}</span></h5>
          <div v-if="!evaluations.length" class="text-muted small">{{ $t('trainEval.none') }}</div>
          <div v-for="e in evaluations" :key="e.id" class="panel mb-2 eval-row">
            <div class="eval-head" role="button" tabindex="0" @click="toggle(e)" @keyup.enter="toggle(e)">
              <input v-model="compare" type="checkbox" class="form-check-input" :value="e.id" :aria-label="$t('trainEval.compareOne', { id: e.id })" @click.stop @keyup.enter.stop />
              <span class="badge" :class="statusClass(e.status)">{{ $t(`trainEval.status.${e.status}`) }}</span>
              <span class="fw-semibold">#{{ e.id }} {{ e.run_name }}</span>
              <span class="text-muted small">{{ e.params.weights || 'best' }}.pt → {{ e.dataset_names.join(' + ') }} · {{ e.split }} · {{ $t('trainEval.imagesN', { n: (e.evaluated_images || e.images || 0).toLocaleString() }) }}</span>
              <span v-if="headline(e)" class="headline ms-auto">{{ headline(e) }}</span>
              <i class="fa small text-muted" :class="[openId === e.id ? 'fa-chevron-up' : 'fa-chevron-down', { 'ms-auto': !headline(e) }]" />
            </div>

            <div v-if="openId === e.id" class="mt-3">
              <div v-if="e.error" class="note danger mb-2"><i class="fa fa-exclamation-triangle" /> <div class="text-break">{{ e.error }}</div></div>

              <div v-if="e.seen_known && e.seen_images && !e.params.exclude_seen" class="note warn mb-2">
                <i class="fa fa-exclamation-triangle" />
                <div>{{ $t('trainEval.resultSeen', { seen: e.seen_images.toLocaleString(), images: e.images.toLocaleString() }) }}</div>
              </div>
              <div v-else-if="e.params.exclude_seen && e.status === 'done'" class="note ok mb-2">
                <i class="fa fa-check-circle" /> <div>{{ $t('trainEval.resultExcluded', { n: e.evaluated_images.toLocaleString(), seen: e.seen_images.toLocaleString() }) }}</div>
              </div>
              <div v-if="e.notes && e.notes.renumbered" class="note mb-2"><i class="fa fa-random" /> <div>{{ $t('trainEval.renumbered') }}</div></div>
              <div v-if="e.notes && e.notes.not_in_data && e.notes.not_in_data.length" class="note mb-2">
                <i class="fa fa-info-circle" /> <div>{{ $t('trainEval.notInData', { names: e.notes.not_in_data.join('、') }) }}</div>
              </div>

              <div v-if="metricRows(e).length" class="kpis mb-3">
                <div v-for="m in metricRows(e)" :key="m.key" class="kpi">
                  <div class="kpi-label">{{ m.label }}</div>
                  <div class="kpi-value">{{ num(m.value) }}</div>
                  <div v-if="m.train != null" class="kpi-sub">
                    {{ $t('trainEval.whileTraining') }} {{ num(m.train) }}
                    <span :class="m.value >= m.train ? 'text-success' : 'text-danger'">（{{ signed(m.value - m.train) }}）</span>
                  </div>
                </div>
              </div>

              <template v-if="e.per_class.length && e.task !== 'classify'">
                <div class="fw-semibold small mb-1">{{ $t('trainEval.perClass') }}</div>
                <div class="table-responsive mb-3">
                  <table class="table table-sm table-hover small mb-0">
                    <thead><tr><th v-for="c in columns(e)" :key="c" :class="{ 'text-end': c !== 'Class' }">{{ c === 'Class' ? $t('trainEval.class') : c }}</th></tr></thead>
                    <tbody>
                      <tr v-for="row in e.per_class" :key="row.Class">
                        <td v-for="c in columns(e)" :key="c" :class="{ 'text-end': c !== 'Class' }">{{ cell(row[c]) }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </template>

              <template v-if="detail && detail.id === e.id">
                <div v-if="detail.image_set && detail.image_set.selection" class="note warn mb-2">
                  <i class="fa fa-balance-scale" />
                  <div>{{ $t('trainEval.selectionWarning', { id: e.run_id, n: detail.image_set.selection.toLocaleString(), total: detail.image_set.total.toLocaleString() }) }}</div>
                </div>
                <details v-if="detail.image_set" class="mb-3">
                  <summary class="fw-semibold small">{{ $t('trainEval.composition', { n: detail.image_set.total.toLocaleString() }) }}</summary>
                  <EvalComposition :composition="detail.image_set.composition" class="mt-2" />
                </details>
                <details v-if="detail.image_set" class="mb-3">
                  <summary class="fw-semibold small">{{ $t('trainEval.imageList', { n: detail.image_set.total.toLocaleString() }) }}</summary>
                  <div class="d-flex flex-wrap gap-2 align-items-center mt-2">
                    <a class="btn btn-sm btn-outline-secondary" :href="`${apiBase}/${e.id}/images?format=txt`" download><i class="fa fa-download" /> txt</a>
                    <a class="btn btn-sm btn-outline-secondary" :href="`${apiBase}/${e.id}/images?format=csv`" download><i class="fa fa-download" /> csv</a>
                    <span class="small text-muted">{{ $t('trainEval.imageListHint') }}</span>
                  </div>
                  <pre class="names">{{ detail.image_set.preview.join('\n') }}</pre>
                  <div v-if="detail.image_set.total > detail.image_set.preview.length" class="small text-muted">{{ $t('trainEval.imageListMore', { n: detail.image_set.preview.length, total: detail.image_set.total.toLocaleString() }) }}</div>
                </details>
                <template v-if="detail.plots.length">
                  <div class="fw-semibold small mb-1">{{ $t('trainEval.plots') }}</div>
                  <div class="plots mb-3">
                    <button v-for="p in orderedPlots" :key="p" type="button" class="plot" :title="p" @click="lightbox = p">
                      <img :src="plotUrl(e, p)" :alt="p" />
                      <span class="text-truncate">{{ p }}</span>
                    </button>
                  </div>
                </template>
                <details v-if="detail.log_tail" :open="e.status === 'running' || e.status === 'failed'" class="mb-2">
                  <summary class="small text-muted">{{ $t('trainEval.output') }}</summary>
                  <pre class="log">{{ detail.log_tail }}</pre>
                </details>
              </template>

              <div class="d-flex flex-wrap align-items-center gap-2">
                <span class="small text-muted me-auto">
                  imgsz {{ e.params.imgsz }} · batch {{ e.params.batch }} · {{ e.creator }}
                  <template v-if="e.speed && e.speed.inference != null"> · {{ $t('trainEval.speed', { ms: e.speed.inference.toFixed(1) }) }}</template>
                </span>
                <button v-if="active(e)" type="button" class="btn btn-sm btn-outline-danger" :disabled="e.stop_requested" @click="stop(e)">
                  <i class="fa fa-stop" /> {{ $t('trainEval.stop') }}
                </button>
                <button v-else type="button" class="btn btn-sm btn-outline-secondary" @click="remove(e)">
                  <i class="fa fa-trash" /> {{ confirmRemove === e.id ? $t('trainEval.confirmRemove') : $t('trainEval.remove') }}
                </button>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- a plot, large -->
    <div v-if="lightbox && detail" class="lightbox" role="dialog" aria-modal="true" :aria-label="lightbox" @click.self="lightbox = null">
      <button type="button" class="btn-close btn-close-white lightbox-close" :aria-label="$t('trainEval.close')" @click="lightbox = null" />
      <button v-if="orderedPlots.length > 1" type="button" class="lightbox-nav prev" :aria-label="$t('trainEval.previous')" @click="stepPlot(-1)">
        <i class="fa fa-chevron-left" />
      </button>
      <figure class="lightbox-figure">
        <img :src="plotUrl(detail, lightbox)" :alt="lightbox" />
        <figcaption>{{ lightbox }}<span v-if="orderedPlots.length > 1" class="ms-2 opacity-75">{{ orderedPlots.indexOf(lightbox) + 1 }} / {{ orderedPlots.length }}</span></figcaption>
      </figure>
      <button v-if="orderedPlots.length > 1" type="button" class="lightbox-nav next" :aria-label="$t('trainEval.next')" @click="stepPlot(1)">
        <i class="fa fa-chevron-right" />
      </button>
    </div>
  </div>
</template>

<script>
import axios from "axios";
import EvalCompare from "@/components/EvalCompare.vue";
import EvalComposition from "@/components/EvalComposition.vue";
import { metricRows } from "@/components/evalMetrics";

const POLL_MS = 3000;
const MAX_MODELS = 8;
const API = "/api/evaluate";

function errorText(error) {
  return ((error.response && error.response.data) || {}).message || String(error);
}

/** One finished training measured on (a part of) another export. */
export default {
  name: "TrainEval",
  components: { EvalCompare, EvalComposition },
  data() {
    return {
      loading: true, denied: "", starting: false,
      runs: [], exports: [], trainer: { alive: true, training: false },
      apiBase: API, selected: [], compare: [], weights: "best", exportId: null, split: "val", imgsz: 640, batch: 16, excludeSeen: false,
      preview: null, previewRequest: 0,
      evaluations: [], openId: null, detail: null, lightbox: null, confirmRemove: null, timer: null
    };
  },
  computed: {
    runId() {
      return this.selected.length ? this.selected[0] : null;
    },
    /** the first one chosen: the others must be of its task */
    run() {
      return this.runs.find(r => r.id === this.runId) || null;
    },
    chosenRuns() {
      return this.selected.map(id => this.runs.find(r => r.id === id)).filter(Boolean);
    },
    /** best / last: what every chosen run still has */
    commonWeights() {
      const all = this.chosenRuns.map(r => r.weights);
      return all.length ? all[0].filter(w => all.every(list => list.includes(w))) : [];
    },
    comparing() {
      return this.compare.map(id => this.evaluations.find(e => e.id === id)).filter(Boolean);
    },
    selectionWarnings() {
      return ((this.preview && this.preview.per_run) || []).filter(r => r.selection);
    },
    taskExports() {
      return this.run ? this.exports.filter(e => e.task === this.run.task) : [];
    },
    chosenExport() {
      return this.taskExports.find(e => e.id === this.exportId) || null;
    },
    canStart() {
      return !!(this.run && this.commonWeights.includes(this.weights) && this.chosenExport
        && this.chosenExport.parts[this.split] && this.trainer.alive);
    },
    orderedPlots() {
      const rank = p => (/PR_curve/.test(p) ? 0 : /confusion_matrix_normalized/.test(p) ? 1 : /confusion/.test(p) ? 2 : /curve/.test(p) ? 3 : 4);
      return [...((this.detail && this.detail.plots) || [])].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
    },
    pickKey() {
      return `${this.selected.join(",")}|${this.exportId}|${this.split}`;
    }
  },
  watch: {
    runId() {
      if (this.run && this.run.imgsz) this.imgsz = this.run.imgsz;
      if (!this.chosenExport) this.exportId = this.taskExports.length ? this.taskExports[0].id : null;
    },
    exportId() {
      const parts = this.chosenExport ? this.chosenExport.parts : {};
      if (!parts[this.split]) this.split = parts.val ? "val" : Object.keys(parts)[0] || "val";
    },
    commonWeights(list) {
      if (list.length && !list.includes(this.weights)) this.weights = list[0];
    },
    pickKey() {
      // chosen together, they share what none of them was trained on
      this.excludeSeen = this.selected.length > 1;
      this.loadPreview();
    },
    excludeSeen() {
      this.loadPreview();
    }
  },
  created() {
    this.load();
    window.addEventListener("keydown", this.onKey);
  },
  beforeUnmount() {
    clearTimeout(this.timer);
    window.removeEventListener("keydown", this.onKey);
  },
  methods: {
    async load() {
      try {
        const [options, list] = await Promise.all([axios.get(`${API}/options`), axios.get(`${API}/`)]);
        this.runs = options.data.runs;
        this.exports = options.data.exports;
        this.trainer = options.data.trainer;
        this.evaluations = list.data.evaluations;
        const wanted = Number(this.$route.query.run);
        const first = this.runs.find(r => r.id === wanted) || this.runs[0];
        this.selected = first ? [first.id] : [];
        this.schedule();
      } catch (error) {
        this.denied = errorText(error);
      } finally {
        this.loading = false;
      }
    },
    active(e) {
      return e.status === "queued" || e.status === "running";
    },
    schedule() {
      clearTimeout(this.timer);
      if (this.evaluations.some(this.active)) this.timer = setTimeout(this.poll, POLL_MS);
    },
    async refresh() {
      const { data } = await axios.get(`${API}/`);
      this.evaluations = data.evaluations;
      if (this.openId && !this.evaluations.some(e => e.id === this.openId)) {
        this.openId = null;
        this.detail = null;
      }
      if (this.openId) await this.loadDetail(this.openId);
    },
    async poll() {
      try {
        await this.refresh();
      } catch {
        // tried again below
      }
      this.schedule();
    },
    async loadDetail(id) {
      const { data } = await axios.get(`${API}/${id}`);
      if (this.openId === id) this.detail = data;
    },
    async loadPreview() {
      const request = ++this.previewRequest;
      this.preview = null;
      if (!this.run || !this.chosenExport || !this.chosenExport.parts[this.split]) return;
      try {
        const { data } = await axios.post(`${API}/preview`, { run_ids: this.selected, export_id: this.exportId, split: this.split, exclude_seen: this.excludeSeen });
        if (request === this.previewRequest) this.preview = data;
      } catch (error) {
        if (request === this.previewRequest) this.$toastr.error(errorText(error));
      }
    },
    async start() {
      this.starting = true;
      try {
        const { data } = await axios.post(`${API}/`, {
          run_ids: this.selected, weights: this.weights, export_id: this.exportId, split: this.split,
          imgsz: this.imgsz, batch: this.batch, exclude_seen: this.excludeSeen
        });
        this.evaluations.unshift(...[...data.evaluations].reverse());
        if (data.evaluations.length > 1) {
          this.compare = data.evaluations.map(e => e.id);
        } else {
          this.openId = data.evaluations[0].id;
          await this.loadDetail(this.openId);
        }
        this.schedule();
      } catch (error) {
        this.$toastr.error(errorText(error));
      } finally {
        this.starting = false;
      }
    },
    stepPlot(by) {
      const plots = this.orderedPlots;
      this.lightbox = plots[(plots.indexOf(this.lightbox) + by + plots.length) % plots.length];
    },
    onKey(event) {
      if (!this.lightbox) return;
      if (event.key === "Escape") this.lightbox = null;
      else if (event.key === "ArrowLeft") this.stepPlot(-1);
      else if (event.key === "ArrowRight") this.stepPlot(1);
    },
    toggle(e) {
      this.confirmRemove = null;
      if (this.openId === e.id) {
        this.openId = null;
        this.detail = null;
        return;
      }
      this.openId = e.id;
      this.detail = null;
      this.loadDetail(e.id).catch(error => this.$toastr.error(errorText(error)));
    },
    async stop(e) {
      try {
        await axios.post(`${API}/${e.id}/stop`);
        await this.refresh();
        this.schedule();
      } catch (error) {
        this.$toastr.error(errorText(error));
      }
    },
    async remove(e) {
      if (this.confirmRemove !== e.id) {
        this.confirmRemove = e.id;
        return;
      }
      try {
        await axios.delete(`${API}/${e.id}`);
        this.confirmRemove = null;
        await this.refresh();
      } catch (error) {
        this.$toastr.error(errorText(error));
      }
    },
    runDisabled(r) {
      return !this.selected.includes(r.id) && (!!this.run && r.task !== this.run.task || this.selected.length >= MAX_MODELS);
    },
    weightLabel(w) {
      if (this.selected.length > 1) return `${w}.pt`;
      const n = w === "last" ? this.run.last_epoch : this.run.best && this.run.best.epoch;
      return n ? this.$t("trainEval.weightEpoch", { name: w, n }) : `${w}.pt`;
    },
    exportLabel(e) {
      const parts = Object.entries(e.parts).map(([k, v]) => `${k} ${v.toLocaleString()}`).join(" / ");
      return `#${e.id} ${e.datasets.join(" + ")} · ${parts} · ${e.created_at.slice(0, 10)}`;
    },
    statusClass(status) {
      return { queued: "text-bg-secondary", running: "text-bg-primary", done: "text-bg-success", failed: "text-bg-danger", stopped: "text-bg-warning" }[status];
    },
    metricRows,
    headline(e) {
      const rows = metricRows(e);
      const main = rows.find(m => /mAP50-95/.test(m.key)) || rows[0];
      return main ? `${main.label} ${this.num(main.value)}` : "";
    },
    columns(e) {
      return Object.keys(e.per_class[0]);
    },
    cell(v) {
      return typeof v === "number" && !Number.isInteger(v) ? v.toFixed(3) : v == null ? "—" : v;
    },
    num(v) {
      return v == null ? "—" : v.toFixed(3);
    },
    signed(v) {
      return `${v >= 0 ? "+" : ""}${v.toFixed(3)}`;
    },
    plotUrl(e, name) {
      return `${API}/${e.id}/files/${encodeURIComponent(name)}`;
    }
  }
};
</script>

<style scoped>
.eval-page {
  text-align: left;
  background: var(--ca-surface);
}
.min-w-0 {
  min-width: 0;
}
.panel {
  background: var(--ca-panel);
  border: 1px solid var(--ca-border);
  border-radius: 10px;
  padding: 14px 16px;
}
.panel-head {
  font-weight: 600;
  margin-bottom: 10px;
}
.step {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #2a78d6;
  color: #fff;
  font-size: 12px;
  margin-right: 4px;
}
.option-label {
  font-size: 13px;
  color: var(--ca-text);
  font-weight: 600;
  margin-bottom: 6px;
}
.option-help {
  font-size: 12px;
  color: var(--ca-text-muted);
  margin-top: 6px;
}
.run-list {
  max-height: 240px;
  overflow-y: auto;
  border: 1px solid var(--ca-border);
  border-radius: 8px;
}
.run-item {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--ca-border);
  cursor: pointer;
  margin: 0;
}
.run-item:last-child {
  border-bottom: 0;
}
.run-item.on {
  background: var(--ca-primary-soft);
}
.run-item.off {
  opacity: 0.45;
  cursor: not-allowed;
}
.per-run {
  margin-top: 4px;
  font-size: 12px;
}
.names {
  background: var(--ca-surface);
  border: 1px solid var(--ca-border);
  border-radius: 6px;
  padding: 8px 10px;
  margin: 8px 0 4px;
  font-size: 11px;
  max-height: 180px;
  overflow: auto;
}
.settings {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
}
.settings input {
  width: 120px;
}
.run-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 14px;
}
.note {
  display: flex;
  gap: 8px;
  align-items: baseline;
  font-size: 13px;
  background: var(--ca-primary-soft);
  border: 1px solid var(--ca-info-bg);
  color: var(--ca-text);
  border-radius: 8px;
  padding: 7px 11px;
}
.note.ok {
  background: var(--ca-success-bg);
  border-color: var(--ca-success-bg);
  color: var(--ca-success-text);
}
.note.warn {
  background: var(--ca-warning-bg);
  border-color: var(--ca-warning-bg);
  color: var(--ca-warning-text);
}
.note.danger {
  background: var(--ca-danger-bg);
  border-color: var(--ca-danger-bg);
  color: var(--ca-danger-text);
}
.eval-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
  cursor: pointer;
}
.headline {
  font-weight: 600;
  font-size: 14px;
}
.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: 10px;
}
.kpi {
  border: 1px solid var(--ca-border);
  border-radius: 10px;
  padding: 10px 12px;
}
.kpi-label {
  font-size: 12px;
  color: var(--ca-text-muted);
  font-weight: 600;
}
.kpi-value {
  font-size: 22px;
  font-weight: 700;
  line-height: 1.3;
}
.kpi-sub {
  font-size: 12px;
  color: var(--ca-text-muted);
}
table th,
table td {
  white-space: nowrap;
}
thead th {
  font-size: 12px;
  color: var(--ca-text-muted);
  font-weight: 600;
}
.plots {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px;
}
.plot {
  display: flex;
  flex-direction: column;
  gap: 2px;
  border: 1px solid var(--ca-border);
  border-radius: 8px;
  padding: 6px;
  font-size: 11px;
  color: var(--ca-text);
  background: var(--ca-panel);
  text-align: left;
  cursor: zoom-in;
  min-width: 0;
}
.plot:hover {
  border-color: var(--ca-primary);
}
.plot img {
  width: 100%;
  height: 160px;
  object-fit: contain;
}
.lightbox {
  position: fixed;
  inset: 0;
  z-index: 1060;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 16px;
  background: rgba(15, 20, 28, 0.85);
}
.lightbox-figure {
  margin: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  color: #fff;
  font-size: 13px;
}
.lightbox-figure img {
  max-width: 100%;
  max-height: calc(var(--vh, 100vh) - 90px);
  object-fit: contain;
  background: var(--ca-panel);
  border-radius: 6px;
}
.lightbox-close {
  position: absolute;
  top: 16px;
  right: 16px;
}
.lightbox-nav {
  flex: 0 0 40px;
  height: 40px;
  border: 0;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.15);
  color: #fff;
}
.lightbox-nav:hover {
  background: rgba(255, 255, 255, 0.3);
}
.log {
  background: #212529;
  color: #e9ecef;
  border-radius: 6px;
  padding: 8px 10px;
  font-size: 11px;
  max-height: 260px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
