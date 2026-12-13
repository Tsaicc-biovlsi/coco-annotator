<template>
  <div class="d-flex align-items-center my-2 my-lg-0 me-2">
    <button
      type="button"
      class="btn btn-outline-light btn-sm"
      :title="theme === 'dark' ? $t('nav.themeLight') : $t('nav.themeDark')"
      :aria-label="theme === 'dark' ? $t('nav.themeLight') : $t('nav.themeDark')"
      @click="toggle"
    >
      <i class="fa" :class="theme === 'dark' ? 'fa-sun-o' : 'fa-moon-o'" aria-hidden="true" />
    </button>
  </div>
</template>

<script>
import { currentTheme, setTheme } from "@/libs/theme";

/** Light / dark theme (dark by default), remembered in this browser. */
export default {
  name: "ThemeSwitcher",
  data() {
    return { theme: currentTheme() };
  },
  methods: {
    toggle() {
      this.theme = setTheme(this.theme === "dark" ? "light" : "dark");
    }
  }
};
</script>
