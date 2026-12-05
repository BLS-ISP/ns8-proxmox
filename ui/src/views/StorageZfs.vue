<template>
  <div class="bx--grid bx--grid--full-width">
    <div class="bx--row">
      <div class="bx--col-lg-16 page-toolbar">
        <div>
          <h2>{{ $t("storage_zfs.title") }}</h2>
          <p class="section-description mg-top-sm">
            {{ $t("storage_zfs.subtitle") }}
          </p>
        </div>
        <NsButton
          kind="secondary"
          :icon="Renew20"
          :loading="loading.getZfsStatus"
          :disabled="loading.getZfsStatus"
          @click="getZfsStatus"
        >
          {{ $t("status.refresh") }}
        </NsButton>
      </div>
    </div>

    <!-- UEFI Secure Boot Blocker / Guard Banner -->
    <div v-if="isSecureBootBlockingZfs" class="bx--row mg-bottom-md">
      <div class="bx--col-lg-14">
        <NsInlineNotification
          kind="error"
          :lowContrast="false"
          :title="$t('storage_zfs.secure_boot_blocked_title')"
          :description="$t('storage_zfs.secure_boot_blocked_description')"
          :showCloseButton="false"
        />
      </div>
    </div>

    <div v-if="saveSuccessMessage" class="bx--row mg-bottom-md">
      <div class="bx--col-lg-14">
        <NsInlineNotification
          kind="success"
          :title="$t('common.saved')"
          :description="saveSuccessMessage"
          :showCloseButton="true"
          @close="saveSuccessMessage = ''"
        />
      </div>
    </div>

    <!-- Safe Default QCOW2 Storage & Host ZFS Telemetry -->
    <div class="bx--row card-grid mg-bottom-lg">
      <div class="bx--col-md-4 bx--col-lg-7 bx--col-max-7">
        <NsInfoCard
          light
          :title="$t('storage_zfs.qcow2_default_card_title')"
          :icon="DataBase32"
        >
          <template slot="content">
            <p class="section-description">
              {{ $t("storage_zfs.qcow2_default_card_description") }}
            </p>
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.pve_storage_id") }}</span>
                <span class="kv-value mono">local-qcow2</span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.snapshot_format") }}</span>
                <span class="kv-value">
                  <cv-tag kind="green" label="QCOW2 (Safe Default)" />
                </span>
              </div>
            </div>
          </template>
        </NsInfoCard>
      </div>

      <div class="bx--col-md-4 bx--col-lg-7 bx--col-max-7">
        <NsInfoCard
          light
          :title="$t('storage_zfs.host_zfs_telemetry_title')"
          :icon="VmdkDisk32"
          :loading="loading.getZfsStatus && !zfsStatus"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.host_os") }}</span>
                <span class="kv-value mono">
                  {{ (zfsStatus && zfsStatus.os_id) || "-" }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.uefi_secure_boot") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="zfsStatus && zfsStatus.secure_boot_enabled"
                    kind="warm-gray"
                    :label="$t('common.enabled')"
                  />
                  <cv-tag
                    v-else
                    kind="green"
                    :label="$t('common.disabled')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.zfs_packages") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="zfsStatus && zfsStatus.zfs_installed"
                    kind="green"
                    :label="$t('storage_zfs.installed')"
                  />
                  <cv-tag
                    v-else
                    kind="gray"
                    :label="$t('storage_zfs.not_installed')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.zfs_kernel_module") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="zfsStatus && zfsStatus.zfs_module_loaded"
                    kind="green"
                    :label="$t('storage_zfs.loaded')"
                  />
                  <cv-tag
                    v-else
                    kind="gray"
                    :label="$t('storage_zfs.not_loaded')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.dev_zfs_passthrough") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="
                      zfsStatus &&
                      zfsStatus.dev_zfs_present &&
                      zfsStatus.zfs_passthrough_enabled
                    "
                    kind="green"
                    :label="$t('common.enabled')"
                  />
                  <cv-tag
                    v-else
                    kind="gray"
                    :label="$t('common.disabled')"
                  />
                </span>
              </div>
            </div>
          </template>
        </NsInfoCard>
      </div>
    </div>

    <!-- Existing ZFS Pools Table -->
    <div v-if="poolsList.length" class="bx--row">
      <div class="bx--col-lg-14">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <VmdkDisk20 />
            <h4>{{ $t("storage_zfs.detected_pools_title") }}</h4>
          </div>
          <cv-structured-list condensed>
            <template slot="headings">
              <cv-structured-list-heading>
                {{ $t("storage_zfs.col_pool_name") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("storage_zfs.col_size") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("storage_zfs.col_free") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("storage_zfs.col_health") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("storage_zfs.col_pve_registered") }}
              </cv-structured-list-heading>
            </template>
            <template slot="items">
              <cv-structured-list-item
                v-for="pool in poolsList"
                :key="pool.name"
              >
                <cv-structured-list-data class="mono">
                  <strong>{{ pool.name }}</strong>
                </cv-structured-list-data>
                <cv-structured-list-data class="mono">
                  {{ pool.size }}
                </cv-structured-list-data>
                <cv-structured-list-data class="mono">
                  {{ pool.free }}
                </cv-structured-list-data>
                <cv-structured-list-data>
                  <cv-tag
                    :kind="pool.health === 'ONLINE' ? 'green' : 'red'"
                    :label="pool.health"
                  />
                </cv-structured-list-data>
                <cv-structured-list-data>
                  <cv-tag
                    :kind="pool.pve_registered ? 'blue' : 'gray'"
                    :label="
                      pool.pve_registered
                        ? $t('common.enabled')
                        : $t('common.disabled')
                    "
                  />
                </cv-structured-list-data>
              </cv-structured-list-item>
            </template>
          </cv-structured-list>
        </cv-tile>
      </div>
    </div>

    <!-- Configure Host-ZFS Installer, Passthrough & Pool Registration -->
    <div class="bx--row">
      <div class="bx--col-lg-14">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <VmdkDisk20 />
            <h4>{{ $t("storage_zfs.configure_zfs_title") }}</h4>
          </div>
          <p class="section-description">
            {{ $t("storage_zfs.configure_zfs_description") }}
          </p>

          <cv-form @submit.prevent="applyZfsConfig">
            <NsToggle
              v-model="installZfs"
              :label="$t('storage_zfs.install_zfs_label')"
              value="installZfs"
              :disabled="loading.configureZfs || isSecureBootBlockingZfs"
            >
              <template slot="tooltip">
                <span>{{ $t("storage_zfs.install_zfs_tooltip") }}</span>
              </template>
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsToggle
              v-model="enablePassthrough"
              :label="$t('storage_zfs.enable_passthrough_label')"
              value="enablePassthrough"
              :disabled="loading.configureZfs"
            >
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsTextInput
              v-model.trim="poolName"
              :label="$t('storage_zfs.pool_name_label')"
              :placeholder="$t('storage_zfs.pool_name_placeholder')"
              :helper-text="$t('storage_zfs.pool_name_helper')"
              :invalid-message="error.import_or_create_pool"
              :disabled="loading.configureZfs"
              ref="import_or_create_pool"
            />

            <NsComboBox
              v-model="selectedDiskDevice"
              :title="$t('storage_zfs.disk_device_label')"
              :label="$t('storage_zfs.disk_device_placeholder')"
              :invalid-message="error.disk_device"
              :auto-filter="true"
              :auto-highlight="true"
              :options="availableDiskOptions"
              :disabled="loading.configureZfs"
              ref="disk_device"
            />

            <NsToggle
              v-model="registerInPve"
              :label="$t('storage_zfs.register_in_pve_label')"
              value="registerInPve"
              :disabled="loading.configureZfs"
            >
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsInlineNotification
              v-if="error.configureZfs"
              kind="error"
              :title="$t('action.configure-zfs')"
              :description="error.configureZfs"
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <div class="button-set-row">
              <NsButton
                kind="primary"
                :icon="Save20"
                :loading="loading.configureZfs"
                :disabled="
                  loading.configureZfs ||
                  (installZfs && isSecureBootBlockingZfs)
                "
                type="submit"
              >
                {{ $t("storage_zfs.apply_zfs_configuration") }}
              </NsButton>
            </div>
          </cv-form>
        </cv-tile>
      </div>
    </div>
  </div>
</template>

<script>
import { mapState } from "vuex";
import {
  QueryParamService,
  PageTitleService,
  TaskService,
  UtilService,
  IconService,
} from "@nethserver/ns8-ui-lib";
import to from "@/utils/to";
import Renew20 from "@carbon/icons-vue/es/renew/20";
import Save20 from "@carbon/icons-vue/es/save/20";
import VmdkDisk20 from "@carbon/icons-vue/es/vmdk-disk/20";
import VmdkDisk32 from "@carbon/icons-vue/es/vmdk-disk/32";
import DataBase32 from "@carbon/icons-vue/es/data--base/32";

export default {
  name: "StorageZfs",
  components: {
    VmdkDisk20,
  },
  mixins: [
    TaskService,
    UtilService,
    IconService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("storage_zfs.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "storage-zfs",
      },
      appName: "Proxmox VE",
      urlCheckInterval: null,
      Renew20,
      Save20,
      VmdkDisk32,
      DataBase32,
      zfsStatus: null,
      installZfs: false,
      enablePassthrough: true,
      poolName: "",
      selectedDiskDevice: "",
      registerInPve: true,
      saveSuccessMessage: "",
      loading: {
        getZfsStatus: false,
        configureZfs: false,
      },
      error: {
        import_or_create_pool: "",
        disk_device: "",
        configureZfs: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core"]),
    isSecureBootBlockingZfs() {
      return Boolean(
        this.zfsStatus &&
          this.zfsStatus.secure_boot_enabled === true &&
          !this.zfsStatus.zfs_module_loaded
      );
    },
    poolsList() {
      return (this.zfsStatus && this.zfsStatus.pools) || [];
    },
    availableDiskOptions() {
      const disks = (this.zfsStatus && this.zfsStatus.available_disks) || [];
      return [
        {
          name: "none",
          label: this.$t("storage_zfs.existing_pool_no_new_disk"),
          value: "",
        },
        ...disks.map((d) => ({
          name: d.device,
          label: `${d.device} — ${d.size} (${d.model || "Disk"})`,
          value: d.device,
        })),
      ];
    },
  },
  watch: {
    instanceName: {
      immediate: true,
      handler(val) {
        if (val && this.core) {
          this.getZfsStatus();
        }
      },
    },
  },
  beforeRouteEnter(toRoute, fromRoute, next) {
    next((vm) => {
      vm.watchQueryData(vm);
      if (vm.core) {
        vm.urlCheckInterval = vm.initUrlBindingForApp(vm, vm.q.page);
      }
    });
  },
  beforeRouteLeave(toRoute, fromRoute, next) {
    if (this.urlCheckInterval) {
      clearInterval(this.urlCheckInterval);
    }
    next();
  },
  methods: {
    async getZfsStatus() {
      if (!this.core || !this.instanceName) {
        return;
      }
      this.loading.getZfsStatus = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `get-zfs-status-completed-${eventId}`,
        this.getZfsStatusCompleted
      );
      this.core.$root.$once(
        `get-zfs-status-aborted-${eventId}`,
        this.getZfsStatusAborted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "get-zfs-status",
          extra: {
            title: this.$t("action.get-zfs-status"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.getZfsStatus = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.get-zfs-status"
          )}`
        );
      }
    },
    getZfsStatusCompleted(taskContext, taskResult) {
      const st = taskResult.output || {};
      this.zfsStatus = st;
      if (st.secure_boot_enabled && !st.zfs_module_loaded) {
        this.installZfs = false;
      } else if (!st.zfs_installed) {
        this.installZfs = true;
      }
      this.enablePassthrough = Boolean(
        st.zfs_passthrough_enabled || st.zfs_module_loaded
      );
      this.loading.getZfsStatus = false;
    },
    getZfsStatusAborted(taskResult) {
      this.loading.getZfsStatus = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("storage_zfs.cannot_load_zfs_status")
      );
    },
    async applyZfsConfig() {
      this.saveSuccessMessage = "";
      this.clearErrors();

      if (this.poolName && !/^[a-zA-Z][a-zA-Z0-9_.-]*$/.test(this.poolName)) {
        this.error.import_or_create_pool = this.$t(
          "storage_zfs.invalid_pool_name"
        );
        return;
      }

      this.loading.configureZfs = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `configure-zfs-completed-${eventId}`,
        this.configureZfsCompleted
      );
      this.core.$root.$once(
        `configure-zfs-aborted-${eventId}`,
        this.configureZfsAborted
      );
      this.core.$root.$once(
        `configure-zfs-validation-failed-${eventId}`,
        this.configureZfsValidationFailed
      );

      const poolVal = this.poolName || "";
      const diskVal = this.selectedDiskDevice || "";

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "configure-zfs",
          data: {
            install_zfs: this.installZfs,
            enable_passthrough: this.enablePassthrough,
            import_or_create_pool: poolVal,
            disk_device: diskVal,
            register_in_pve: this.registerInPve,
          },
          extra: {
            title: this.$t("action.configure-zfs"),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.configureZfs = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.configure-zfs"
          )}`
        );
      }
    },
    configureZfsCompleted(taskContext, taskResult) {
      this.loading.configureZfs = false;
      const out = (taskResult && taskResult.output) || {};
      this.saveSuccessMessage = this.$t("storage_zfs.zfs_configured_message", {
        pool: out.pool || this.poolName || "ZFS",
      });
      this.getZfsStatus();
    },
    configureZfsAborted(taskResult) {
      this.loading.configureZfs = false;
      this.error.configureZfs = this.$t("error.generic_error");
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("action.configure-zfs")
      );
    },
    configureZfsValidationFailed(validationErrors) {
      this.loading.configureZfs = false;
      for (const validationError of validationErrors) {
        const param = validationError.parameter || validationError.field;
        const msg = this.getI18nStringWithFallback(
          "storage_zfs.validation_" + validationError.error,
          "error." + validationError.error,
          this.core
        );
        if (param === "import_or_create_pool") {
          this.error.import_or_create_pool = msg;
        }
        this.error.configureZfs = msg;
      }
    },
  },
};
</script>
