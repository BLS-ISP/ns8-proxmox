<template>
  <div class="app-side-menu-content">
    <div class="instance-name">
      <div v-if="instanceLabel">{{ instanceLabel }}</div>
      <div v-else-if="instanceName">{{ instanceName }}</div>
      <cv-skeleton-text v-else :width="'80%'" class="mg-top-sm" />
      <div v-if="instanceLabel && instanceName" class="instance-id">
        {{ instanceName }}
      </div>
    </div>

    <cv-side-nav-items>
      <cv-side-nav-link
        @click="goToSection('status')"
        :active="isLinkActive('status')"
      >
        <template v-slot:nav-icon>
          <Activity20 />
        </template>
        <span>{{ $t("status.title") }}</span>
      </cv-side-nav-link>

      <cv-side-nav-link
        @click="goToSection('networking')"
        :active="isLinkActive('networking')"
      >
        <template v-slot:nav-icon>
          <Network_320 />
        </template>
        <span>{{ $t("networking.title") }}</span>
      </cv-side-nav-link>

      <cv-side-nav-link
        @click="goToSection('storage-zfs')"
        :active="isLinkActive('storage-zfs')"
      >
        <template v-slot:nav-icon>
          <VmdkDisk20 />
        </template>
        <span>{{ $t("storage_zfs.title") }}</span>
      </cv-side-nav-link>

      <cv-side-nav-link
        @click="goToSection('multi-node')"
        :active="isLinkActive('multi-node')"
      >
        <template v-slot:nav-icon>
          <EdgeCluster20 />
        </template>
        <span>{{ $t("multinode.title") }}</span>
      </cv-side-nav-link>

      <cv-side-nav-link
        @click="goToSection('settings')"
        :active="isLinkActive('settings')"
      >
        <template v-slot:nav-icon>
          <Settings20 />
        </template>
        <span>{{ $t("settings.title") }}</span>
      </cv-side-nav-link>

      <cv-side-nav-link
        @click="goToSection('about')"
        :active="isLinkActive('about')"
      >
        <template v-slot:nav-icon>
          <Information20 />
        </template>
        <span>{{ $t("about.title") }}</span>
      </cv-side-nav-link>
    </cv-side-nav-items>
  </div>
</template>

<script>
import { mapState, mapActions } from "vuex";
import { QueryParamService, UtilService } from "@nethserver/ns8-ui-lib";
import Activity20 from "@carbon/icons-vue/es/activity/20";
import Network_320 from "@carbon/icons-vue/es/network--3/20";
import VmdkDisk20 from "@carbon/icons-vue/es/vmdk-disk/20";
import EdgeCluster20 from "@carbon/icons-vue/es/edge-cluster/20";
import Settings20 from "@carbon/icons-vue/es/settings/20";
import Information20 from "@carbon/icons-vue/es/information/20";

export default {
  name: "AppSideMenuContent",
  components: {
    Activity20,
    Network_320,
    VmdkDisk20,
    EdgeCluster20,
    Settings20,
    Information20,
  },
  mixins: [QueryParamService, UtilService],
  computed: {
    ...mapState(["instanceName", "instanceLabel", "core"]),
  },
  methods: {
    ...mapActions(["setAppSideMenuShownInStore"]),
    isLinkActive(page) {
      return this.getPage() === page || this.$route.path === `/${page}`;
    },
    goToSection(page) {
      if (this.core && this.instanceName) {
        this.goToAppPage(this.instanceName, page);
      } else if (this.$route.path !== `/${page}`) {
        this.$router.push(`/${page}`);
      }
      this.setAppSideMenuShownInStore(false);
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/variables";

.instance-name {
  padding: 1rem 1rem 0.75rem 1rem;
  font-weight: 600;
  font-size: 1rem;
  color: $ui-01;
  border-bottom: 1px solid #393939;
  margin-bottom: 0.5rem;
}

.instance-id {
  font-size: 0.75rem;
  font-weight: 400;
  color: #c6c6c6;
  margin-top: 0.25rem;
}
</style>
