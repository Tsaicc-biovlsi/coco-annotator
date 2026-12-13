<template>
  <section class="panel">
    <div class="d-flex align-items-center mb-2">
      <span class="fw-semibold me-auto"><i class="fa fa-columns text-primary" /> {{ $t('trainEval.compare.title') }}</span>
      <button type="button" class="btn-close btn-sm" :aria-label="$t('trainEval.compare.close')" @click="$emit('close')" />
    </div>

    <div class="note mb-2" :class="setState === 'same' ? 'ok' : 'danger'">
      <i class="fa" :class="setState === 'same' ? 'fa-check-circle' : 'fa-exclamation-triangle'" />
      <div>{{ $t(`trainEval.compare.${setState}`) }}</div>
    </div>
    <div v-if="settingsDiffer" class="note warn mb-2"><i class="fa fa-info-circle" /> <div>{{ $t('trainEval.compare.settingsDiffer') }}</div></div>

    <div class="table-responsive mb-3">
      <table class="table table-sm small mb-0">
        <thead>
          <tr><th>{{ $t('trainEval.compare.model') }}</th><th v-for="e in evaluations" :key="e.id" class="text-end">#{{ e.run_id }} {{ e.run_name }}</th></tr>
        </thead>
        <tbody>
          <tr><td class="label">{{ $t('trainEval.compare.weights') }}</td><td v-for="e in evaluations" :key="e.id" class="text-end">{{ e.params.weights || 'best' }}.pt · imgsz {{ e.params.imgsz }}</td></tr>
          <tr><td class="label">{{ $t('trainEval.compare.part') }}</td><td v-for="e in evaluations" :key="e.id" class="text-end">#{{ e.export_id }} {{ e.split }}</td></tr>
          <tr><td class="label">{{ $t('trainEval.compare.images') }}</td><td v-for="e in evaluations" :key="e.id" class="text-end fw-semibold">{{ count(e.evaluated_images) }}</td></tr>
          <tr><td class="label">{{ $t('trainEval.compare.instances') }}</td><td v-for="e in evaluations" :key="e.id" class="text-end fw-semibold">{{ count(instances(e)) }}</td></tr>
          <tr v-for="m in metrics" :key="m.key">
            <td class="label">{{ m.label }}</td>
            <td v-for="(v, i) in m.values" :key="i" class="text-end" :class="{ best: v != null && v === m.top && m.several }">{{ v == null ? placeholder(i) : v.toFixed(3) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <template v-if="classes.rows.length">
      <div class="fw-semibold small mb-1">{{ $t('trainEval.compare.perClass', { metric: classes.metric }) }}</div>
      <div class="table-responsive">
        <table class="table table-sm table-hover small mb-0">
          <thead><tr><th>{{ $t('trainEval.compare.class') }}</th><th v-for="e in evaluations" :key="e.id" class="text-end">#{{ e.run_id }}</th></tr></thead>
          <tbody>
            <tr v-for="row in classes.rows" :key="row.name">
              <td>{{ row.name }}</td>
              <td v-for="(c, i) in row.cells" :key="i" class="text-end" :class="{ best: c.value != null && c.value === row.top && row.several }">
                <template v-if="c.value != null">{{ c.value.toFixed(3) }} <span class="text-muted">（{{ c.instances }}）</span></template>
                <template v-else>—</template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<script>
import { metricRows } from "@/components/evalMetrics";

function top(values) {
  const numbers = values.filter(v => v != null);
  return { top: numbers.length ? Math.max(...numbers) : null, several: numbers.length > 1 };
}

/** Evaluations side by side, and whether they answered the same questions. */
export default {
  name: "EvalCompare",
  props: { evaluations: { type: Array, required: true } },
  emits: ["close"],
  computed: {
    setState() {
      const prints = this.evaluations.map(e => e.fingerprint);
      if (prints.some(p => !p)) return "unknownSet";
      return new Set(prints).size === 1 ? "same" : "different";
    },
    settingsDiffer() {
      const keys = this.evaluations.map(e => `${e.params.weights || "best"}|${e.params.imgsz}`);
      return new Set(keys).size > 1;
    },
    metrics() {
      const perEval = this.evaluations.map(e => metricRows(e));
      const labels = new Map();
      perEval.flat().forEach(m => labels.set(m.key, m.label));
      return [...labels].map(([key, label]) => {
        const values = perEval.map(rows => (rows.find(m => m.key === key) || {}).value ?? null);
        return { key, label, values, ...top(values) };
      });
    },
    /** the main mAP (masks / keypoints when there are, as in Ultralytics' last column) */
    classes() {
      const metricOf = e => Object.keys((e.per_class || [])[0] || {}).filter(k => k.includes("mAP50-95")).pop();
      const first = this.evaluations.find(e => e.task !== "classify" && metricOf(e));
      if (!first) return { metric: "", rows: [] };
      const metric = metricOf(first);
      const names = [...new Set(this.evaluations.flatMap(e => (e.per_class || []).map(c => c.Class)))];
      const rows = names.map(name => {
        const cells = this.evaluations.map(e => {
          const row = (e.per_class || []).find(c => c.Class === name);
          return { value: row && row[metric] != null ? row[metric] : null, instances: row ? row.Instances : 0 };
        });
        return { name, cells, ...top(cells.map(c => c.value)) };
      });
      return { metric, rows };
    }
  },
  methods: {
    instances(e) {
      if (e.set_instances != null) return e.set_instances;
      return e.per_class && e.per_class.length && e.per_class[0].Instances != null
        ? e.per_class.reduce((sum, c) => sum + (c.Instances || 0), 0) : null;
    },
    count(n) {
      return n == null ? "—" : n.toLocaleString();
    },
    placeholder(i) {
      const e = this.evaluations[i];
      return e.status === "done" ? "—" : this.$t("trainEval.compare.notDone");
    }
  }
};
</script>

<style scoped>
.panel {
  background: var(--ca-panel);
  border: 1px solid var(--ca-info-bg);
  border-radius: 10px;
  padding: 14px 16px;
}
.note {
  display: flex;
  gap: 8px;
  align-items: baseline;
  font-size: 13px;
  border: 1px solid;
  border-radius: 8px;
  padding: 7px 11px;
}
.note.ok { background: var(--ca-success-bg); border-color: var(--ca-success-bg); color: var(--ca-success-text); }
.note.warn { background: var(--ca-warning-bg); border-color: var(--ca-warning-bg); color: var(--ca-warning-text); }
.note.danger { background: var(--ca-danger-bg); border-color: var(--ca-danger-bg); color: var(--ca-danger-text); }
th, td { white-space: nowrap; }
th { font-size: 12px; color: var(--ca-text-muted); font-weight: 600; }
.label { color: var(--ca-text-muted); }
.best { font-weight: 700; color: var(--ca-success-text); }
</style>
