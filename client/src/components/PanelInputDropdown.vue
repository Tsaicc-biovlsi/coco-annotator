<template>
  <div class="input-group tool-input-group">
    <span class="input-group-text tool-option-font tool-option-pre">{{ name }}</span>
    <select v-model="localValue" class="form-select tool-option-input">
      <option :key="option.key" v-for="option in options" :value="option.key" :selected="option.selected">{{ $tr('option', option.value) }}</option>
    </select>
  </div>
</template>

<script>
export default {
  name: "PanelInputDropdown",
  emits: ["update:value"],
  props: {
    name: {
      type: String,
      required: true
    },
    value: {
      type: [Number, Array, Object, String],
      required: true
    },
    values: {
      type: Object,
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
  },
  computed: {
    options() {
      let array = [];
      Object.keys(this.values).forEach(k => {
        array.push({
          key: k,
          value: this.values[k],
          selected: this.value == k
        });
      });
      return array;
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
