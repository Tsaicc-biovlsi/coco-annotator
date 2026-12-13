<template>
  <div>
    <div class="chips">
      <span class="chip">{{ $t('trainEval.comp.images') }} <b>{{ composition.images.toLocaleString() }}</b></span>
      <span class="chip">{{ $t('trainEval.comp.instances') }} <b>{{ composition.instances.toLocaleString() }}</b></span>
      <span class="chip">{{ $t('trainEval.comp.negatives') }} <b>{{ composition.negatives.toLocaleString() }}</b></span>
    </div>
    <template v-if="sources.length">
      <div class="head">{{ $t('trainEval.comp.sources') }}</div>
      <div v-for="s in sources" :key="s.name" class="source">
        <span class="text-break">{{ s.name }}</span>
        <span class="text-muted">{{ s.images.toLocaleString() }}（{{ percent(s.images) }}%）</span>
        <span v-if="s.new_for.length" class="new-tag">{{ $t('trainEval.comp.newFor', { ids: s.new_for.map(i => '#' + i).join('、') }) }}</span>
      </div>
    </template>
    <div class="head">{{ $t('trainEval.comp.classes') }}</div>
    <div class="table-responsive">
      <table class="table table-sm small mb-0">
        <thead><tr><th>{{ $t('trainEval.comp.class') }}</th><th class="text-end">{{ $t('trainEval.comp.imagesCol') }}</th><th class="text-end">{{ $t('trainEval.comp.instancesCol') }}</th></tr></thead>
        <tbody>
          <tr v-for="c in composition.classes" :key="c.name" :class="{ 'text-muted': !c.instances }">
            <td>{{ c.name }}</td><td class="text-end">{{ c.images.toLocaleString() }}</td><td class="text-end">{{ c.instances.toLocaleString() }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script>
/** What an evaluation's pictures hold: objects per class, negatives, sources. */
export default {
  name: "EvalComposition",
  props: { composition: { type: Object, required: true } },
  computed: {
    sources() {
      return (this.composition.sources || []).filter(s => s.name);
    }
  },
  methods: {
    percent(n) {
      return this.composition.images ? Math.round((100 * n) / this.composition.images) : 0;
    }
  }
};
</script>

<style scoped>
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip {
  border: 1px solid var(--ca-border);
  border-radius: 999px;
  padding: 2px 11px;
  font-size: 13px;
}
.head {
  font-size: 12px;
  font-weight: 600;
  color: var(--ca-text-muted);
  margin: 10px 0 4px;
}
.source {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  font-size: 13px;
}
.new-tag {
  font-size: 11px;
  border-radius: 999px;
  padding: 0 8px;
  background: var(--ca-success-bg);
  color: var(--ca-success-text);
}
th {
  font-size: 12px;
  color: var(--ca-text-muted);
  font-weight: 600;
}
</style>
