<template>
  <cv-side-nav id="side-nav" fixed expanded class="app-side-nav">
    <AppSideMenuContent />
  </cv-side-nav>
</template>

<script>
import AppSideMenuContent from "./AppSideMenuContent.vue";

export default {
  name: "AppSideMenu",
  components: {
    AppSideMenuContent,
  },
};
</script>

<style scoped lang="scss">
@import "../styles/variables";

.app-side-nav {
  background-color: #161616;
  color: #f4f4f4;
  top: 0;
  z-index: 1000;
}

@media (max-width: $breakpoint-medium) {
  .app-side-nav {
    display: none;
  }
}
</style>
