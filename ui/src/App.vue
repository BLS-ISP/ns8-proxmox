<template>
  <div id="ns8-app" class="ns-app">
    <cv-content id="main-content" class="ns-app-content">
      <AppSideMenu />
      <AppMobileSideMenu />
      <router-view />
    </cv-content>
  </div>
</template>

<script>
import { mapState, mapActions } from "vuex";
import {
  QueryParamService,
  TaskService,
  UtilService,
} from "@nethserver/ns8-ui-lib";
import to from "@/utils/to";
import AppSideMenu from "./components/AppSideMenu.vue";
import AppMobileSideMenu from "./components/AppMobileSideMenu.vue";

export default {
  name: "App",
  components: {
    AppSideMenu,
    AppMobileSideMenu,
  },
  mixins: [QueryParamService, TaskService, UtilService],
  computed: {
    ...mapState(["instanceName", "instanceLabel", "core"]),
  },
  created() {
    const core = window.parent && window.parent.core ? window.parent.core : null;
    this.setCoreInStore(core);

    if (core && core.$root) {
      core.$root.$on("toggleMobileSideMenu", this.toggleMobileSideMenu);
    }

    // Listen for route changes dispatched by QueryParamService
    window.addEventListener("changeRoute", this.onChangeRoute);

    // Sync initial page query parameter
    const page = this.getPage() || "status";
    if (this.$route.path !== `/${page}`) {
      this.$router.replace(`/${page}`).catch(() => {});
    }

    // Extract module instance ID from parent URL hash (#/apps/proxmox1?page=status)
    let instanceName = "";
    if (window.parent && window.parent.location && window.parent.location.hash) {
      const match = /#\/apps\/([a-zA-Z0-9_-]+)/.exec(
        window.parent.location.hash
      );
      if (match && match[1]) {
        instanceName = match[1];
      }
    }
    this.setInstanceNameInStore(instanceName);

    if (core && instanceName) {
      this.listInstalledModules();
    } else {
      this.setFirstLoadCompleteInStore(true);
    }
  },
  beforeDestroy() {
    if (this.core && this.core.$root) {
      this.core.$root.$off("toggleMobileSideMenu", this.toggleMobileSideMenu);
    }
    window.removeEventListener("changeRoute", this.onChangeRoute);
  },
  methods: {
    ...mapActions([
      "setInstanceNameInStore",
      "setInstanceLabelInStore",
      "setCoreInStore",
      "setAppSideMenuShownInStore",
      "setFirstLoadCompleteInStore",
    ]),
    toggleMobileSideMenu() {
      this.setAppSideMenuShownInStore(!this.$store.state.isAppSideMenuShown);
    },
    onChangeRoute(e) {
      const requestedPage = e.detail;
      if (requestedPage && this.$route.path !== `/${requestedPage}`) {
        this.$router.replace(`/${requestedPage}`).catch(() => {});
      }
    },
    async listInstalledModules() {
      const taskAction = "list-installed-modules";
      const eventId = this.getUuid();

      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.listInstalledModulesCompleted
      );
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.listInstalledModulesAborted
      );

      const res = await to(
        this.createClusterTaskForApp({
          action: taskAction,
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action." + taskAction
          )}`
        );
        this.setFirstLoadCompleteInStore(true);
      }
    },
    listInstalledModulesCompleted(taskContext, taskResult) {
      const modulesByImage = taskResult.output || {};
      let currentInstance = null;

      for (const instances of Object.values(modulesByImage)) {
        if (Array.isArray(instances)) {
          const found = instances.find((m) => m.id === this.instanceName);
          if (found) {
            currentInstance = found;
            break;
          }
        }
      }

      if (currentInstance && currentInstance.ui_name) {
        this.setInstanceLabelInStore(currentInstance.ui_name);
      } else {
        this.setInstanceLabelInStore("");
      }
      this.setFirstLoadCompleteInStore(true);
    },
    listInstalledModulesAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("error.cannot_retrieve_installed_modules")
      );
      this.setFirstLoadCompleteInStore(true);
    },
  },
};
</script>

<style lang="scss">
@import "./styles/base";
</style>
