<template>
  <button
    class="btn btn-outline-light tool-input-button"
    @click="$emit('click')"
  >
    {{ name }}
  </button>
</template>

<script>
export default {
  name: "PanelButton",
  emits: ["click"],
  props: {
    name: {
      type: String,
      required: true
    }
  }
};
</script>

<style scoped>
.tool-input-button {
  height: 20px;
  border-color: var(--ca-border);
  padding: 0 0 0 11px;
  font-size: 12px;
  width: 100%;
}

.tool-input-button:hover {
  border-color: lightgray;
  background-color: var(--ca-panel);
}
</style>
