<template>
  <div class="input-group tool-input-group">
    <span class="input-group-text tool-option-font tool-option-pre">{{ name }}</span>
    <input
      v-model="localValue"
      class="form-control tool-option-input"
      @keyup.enter="$emit('submit')"
    />
  </div>
</template>

<script>
export default {
  name: "PanelInputString",
  emits: ["submit", "update:value"],
  props: {
    name: {
      type: String,
      required: true
    },
    value: {
      type: String,
      required: true
    }
  },
  data() {
    return {
      localValue: this.value
    };
  },
  watch: {
    localValue() {
      this.$emit("update:value", this.localValue);
    },
    value(newValue) {
      this.localValue = newValue;
    }
  }
};
</script>

<style scoped>
.tool-input-group {
  padding-top: 3px;
}

.tool-option-pre {
  background-color: var(--ca-surface);
}

.tool-option-font {
  border-color: var(--ca-border);
  background-color: var(--ca-surface);
  color: white;
  font-size: 12px;
  height: 20px;
}

.tool-option-input {
  display: table-cell;
  border-color: var(--ca-border);
  color: white;
  padding: 0 0 0 3px;
  background-color: var(--ca-surface);
  font-size: 12px;
  height: 20px;
}
</style>
