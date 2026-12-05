<template>
  <div class="bx--grid bx--grid--full-width">
    <div class="bx--row">
      <div class="bx--col-lg-16 page-toolbar">
        <div>
          <h2>{{ $t("status.title") }}</h2>
          <p class="section-description mg-top-sm">
            {{ $t("status.control_center_subtitle") }}
          </p>
        </div>
        <div class="button-set-row mg-top-sm">
          <NsButton
            kind="secondary"
            :icon="Renew20"
            :loading="isRefreshing"
            :disabled="isRefreshing"
            @click="refreshAll"
          >
            {{ $t("status.refresh") }}
          </NsButton>
          <NsButton
            v-if="pveLaunchUrl"
            kind="primary"
            :icon="Launch20"
            @click="openProxmoxWebUi"
          >
            {{ $t("status.open_proxmox_ve") }}
          </NsButton>
        </div>
      </div>
    </div>

    <!-- Prominent VM-Backup-Warnampel -->
    <div
      v-if="
        config &&
        config.backup_status &&
        config.backup_status.warning_active === true
      "
      class="bx--row mg-bottom-md"
    >
      <div class="bx--col-lg-16">
        <NsInlineNotification
          kind="warning"
          :lowContrast="false"
          :title="$t('status.backup_warning_title')"
          :description="$t('status.backup_warning_description')"
          :actionLabel="pveLaunchUrl ? $t('status.open_proxmox_ve') : ''"
          @action="openProxmoxWebUi"
          :showCloseButton="false"
        />
      </div>
    </div>

    <!-- Green VM Backup Guard confirmation when >= 1 PVE backup job exists -->
    <div
      v-else-if="
        config &&
        config.backup_status &&
        config.backup_status.has_backup_jobs === true
      "
      class="bx--row mg-bottom-md"
    >
      <div class="bx--col-lg-16">
        <NsInlineNotification
          kind="success"
          :title="$t('status.backup_guard_ok_title')"
          :description="
            $t('status.backup_guard_ok_description', {
              count: config.backup_status.job_count,
            })
          "
          :showCloseButton="false"
        />
      </div>
    </div>

    <!-- KVM Hardware Virtualization Missing Warning -->
    <div
      v-if="config && config.kvm_available === false"
      class="bx--row mg-bottom-md"
    >
      <div class="bx--col-lg-16">
        <NsInlineNotification
          kind="warning"
          :title="$t('status.kvm_missing_title')"
          :description="$t('status.kvm_missing_description')"
          :showCloseButton="false"
        />
      </div>
    </div>

    <!-- Pending Host-LAN-Bridge Dead-Man's-Switch Warning -->
    <div
      v-if="networkConfig && networkConfig.rollback_pending === true"
      class="bx--row mg-bottom-md"
    >
      <div class="bx--col-lg-16">
        <NsInlineNotification
          kind="warning"
          :lowContrast="false"
          :title="$t('networking.rollback_pending_title')"
          :description="$t('status.bridge_rollback_pending_banner')"
          :actionLabel="$t('networking.confirm_connection')"
          @action="goToPage('networking')"
          :showCloseButton="false"
        />
      </div>
    </div>

    <!-- Scope notice: VM/LXC operations live in Proxmox WebUI -->
    <div class="bx--row mg-bottom-lg">
      <div class="bx--col-lg-16">
        <NsInlineNotification
          kind="info"
          :title="$t('status.scope_notice_title')"
          :description="$t('status.scope_notice_description')"
          :showCloseButton="false"
        />
      </div>
    </div>

    <!-- Main Infrastructure Cards -->
    <div class="bx--row card-grid mg-bottom-lg">
      <!-- Card 1: Proxmox VE WebUI & Access -->
      <div class="bx--col-md-4 bx--col-lg-8 bx--col-max-8">
        <NsInfoCard
          light
          :title="$t('status.pve_access_card_title')"
          :icon="Application32"
          :loading="loading.getConfiguration"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.pve_url") }}</span>
                <span class="kv-value">
                  <a
                    v-if="pveLaunchUrl"
                    :href="pveLaunchUrl"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ pveLaunchUrl }}
                  </a>
                  <span v-else>{{ $t("status.not_configured") }}</span>
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.pve_runtime") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="config && config.pve_running"
                    kind="green"
                    :label="$t('status.running')"
                  />
                  <cv-tag
                    v-else
                    kind="red"
                    :label="$t('status.stopped')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.emergency_port") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="config && config.emergency_port_enabled"
                    kind="warm-gray"
                    :label="$t('status.emergency_port_active')"
                  />
                  <cv-tag
                    v-else
                    kind="gray"
                    :label="$t('status.emergency_port_closed')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.ad_ldap_realm") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="config && config.ad_sync_enabled && config.user_domain"
                    kind="blue"
                    :label="config.user_domain"
                  />
                  <span v-else>{{ $t("status.pam_only") }}</span>
                </span>
              </div>
            </div>
            <div class="button-set-row">
              <NsButton
                v-if="pveLaunchUrl"
                kind="primary"
                size="field"
                :icon="Launch20"
                @click="openProxmoxWebUi"
              >
                {{ $t("status.open_proxmox_ve") }}
              </NsButton>
              <NsButton
                kind="ghost"
                size="field"
                :icon="ArrowRight20"
                @click="goToPage('settings')"
              >
                {{ $t("settings.title") }}
              </NsButton>
            </div>
          </template>
        </NsInfoCard>
      </div>

      <!-- Card 2: Node & Deterministic Overlay Identity -->
      <div class="bx--col-md-4 bx--col-lg-8 bx--col-max-8">
        <NsInfoCard
          light
          :title="$t('status.node_identity_card_title')"
          :icon="EdgeNode32"
          :loading="loading.getConfiguration || loading.getStatus"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.installation_node") }}</span>
                <span class="kv-value">
                  {{
                    status && status.node
                      ? `${$t("common.node")} ${status.node}`
                      : "-"
                  }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.pve_hostname") }}</span>
                <span class="kv-value mono">
                  {{ (config && config.pve_hostname) || "-" }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.pve_overlay_ip") }}</span>
                <span class="kv-value mono">
                  {{ (config && config.pve_node_ip) || "-" }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.kvm_acceleration") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="config && config.kvm_available"
                    kind="green"
                    :label="$t('status.kvm_ready')"
                  />
                  <cv-tag
                    v-else
                    kind="red"
                    :label="$t('status.kvm_unavailable')"
                  />
                </span>
              </div>
            </div>
          </template>
        </NsInfoCard>
      </div>

      <!-- Card 3: VM Network Mode -->
      <div class="bx--col-md-4 bx--col-lg-5 bx--col-max-5">
        <NsInfoCard
          light
          :title="$t('networking.title')"
          :icon="Network_332"
          :loading="loading.getNetworkConfig"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.network_mode") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="networkConfig && networkConfig.mode === 'lan-bridge'"
                    kind="green"
                    :label="$t('networking.mode_lan_bridge')"
                  />
                  <cv-tag
                    v-else
                    kind="blue"
                    :label="$t('networking.mode_nat')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("networking.bridge_device") }}</span>
                <span class="kv-value mono">
                  {{
                    networkConfig && networkConfig.bridge_name
                      ? `${networkConfig.bridge_name} (${networkConfig.bridged_nic})`
                      : "vmbr0 (NAT)"
                  }}
                </span>
              </div>
            </div>
            <div class="button-set-row">
              <NsButton
                kind="ghost"
                size="field"
                :icon="ArrowRight20"
                @click="goToPage('networking')"
              >
                {{ $t("status.manage_networking") }}
              </NsButton>
            </div>
          </template>
        </NsInfoCard>
      </div>

      <!-- Card 4: Storage & Host-ZFS -->
      <div class="bx--col-md-4 bx--col-lg-5 bx--col-max-5">
        <NsInfoCard
          light
          :title="$t('storage_zfs.title')"
          :icon="VmdkDisk32"
          :loading="loading.getZfsStatus"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("storage_zfs.default_storage") }}</span>
                <span class="kv-value mono">local-qcow2</span>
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
                <span class="kv-label">{{ $t("storage_zfs.pools_count") }}</span>
                <span class="kv-value">
                  {{ zfsStatus && zfsStatus.pools ? zfsStatus.pools.length : 0 }}
                </span>
              </div>
            </div>
            <div class="button-set-row">
              <NsButton
                kind="ghost"
                size="field"
                :icon="ArrowRight20"
                @click="goToPage('storage-zfs')"
              >
                {{ $t("status.manage_storage") }}
              </NsButton>
            </div>
          </template>
        </NsInfoCard>
      </div>

      <!-- Card 5: Multi-Node WireGuard Mesh -->
      <div class="bx--col-md-4 bx--col-lg-6 bx--col-max-6">
        <NsInfoCard
          light
          :title="$t('multinode.title')"
          :icon="EdgeCluster32"
          :loading="loading.getMultinodeStatus"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("multinode.active_mode") }}</span>
                <span class="kv-value">
                  <cv-tag
                    v-if="
                      multinodeStatus &&
                      multinodeStatus.mode === 'corosync-lan'
                    "
                    kind="green"
                    :label="$t('multinode.mode_corosync_lan')"
                  />
                  <cv-tag
                    v-else-if="
                      multinodeStatus &&
                      multinodeStatus.mode === 'wan-federation'
                    "
                    kind="teal"
                    :label="$t('multinode.mode_wan_federation')"
                  />
                  <cv-tag
                    v-else
                    kind="gray"
                    :label="$t('multinode.mode_standalone')"
                  />
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("multinode.wg_peers_detected") }}</span>
                <span class="kv-value">
                  {{
                    multinodeStatus && multinodeStatus.peers
                      ? multinodeStatus.peers.length
                      : 0
                  }}
                </span>
              </div>
            </div>
            <div class="button-set-row">
              <NsButton
                kind="ghost"
                size="field"
                :icon="ArrowRight20"
                @click="goToPage('multi-node')"
              >
                {{ $t("status.manage_multinode") }}
              </NsButton>
            </div>
          </template>
        </NsInfoCard>
      </div>
    </div>

    <!-- NS8 Restic Config Backup & Systemd Services & Container Metrics -->
    <div class="bx--row mg-bottom-md">
      <div class="bx--col-lg-16">
        <h4>{{ $t("status.ns8_runtime_and_config_backup") }}</h4>
      </div>
    </div>

    <div class="bx--row card-grid mg-bottom-lg">
      <!-- NS8 Config Backup Card -->
      <div class="bx--col-md-4 bx--col-lg-5 bx--col-max-5">
        <NsBackupCard
          :title="$t('backup.title_config_only')"
          :noBackupMessage="$t('backup.no_instance_backup')"
          :goToBackupLabel="$t('backup.go_to_backup')"
          :repositoryLabel="$t('backup.repository')"
          :statusLabel="$t('common.status')"
          :statusSuccessLabel="$t('common.success')"
          :statusNotRunLabel="$t('backup.backup_has_not_run_yet')"
          :statusErrorLabel="$t('error.error')"
          :completedLabel="$t('backup.completed')"
          :durationLabel="$t('backup.duration')"
          :totalSizeLabel="$t('backup.total_size')"
          :totalFileCountLabel="$t('backup.total_file_count')"
          :backupDisabledLabel="$t('common.disabled')"
          :showOnlyGeneralInfo="false"
          :moduleId="instanceName"
          :moduleUiName="instanceLabel"
          :repositories="backupRepositories"
          :backups="backups"
          :loading="loading.listBackupRepositories || loading.listBackups"
          :coreContext="core"
          light
        />
      </div>

      <!-- Logs Card -->
      <div class="bx--col-md-4 bx--col-lg-5 bx--col-max-5">
        <NsSystemLogsCard
          :title="$t('status.app_logs')"
          :description="
            $t('status.follow_logs_in_loki', {
              name: instanceLabel || instanceName,
            })
          "
          :buttonLabel="$t('status.go_to_logs')"
          :routerLink="`/system-logs?searchQuery=&context=module&selectedAppId=${instanceName}&followLogs=false`"
          :coreContext="core"
          light
        />
      </div>

      <!-- Container Images Size Card -->
      <div class="bx--col-md-4 bx--col-lg-6 bx--col-max-6">
        <NsInfoCard
          light
          :title="$t('status.app_images')"
          :icon="Cube32"
          :loading="loading.getStatus"
        >
          <template slot="content">
            <div
              v-if="status && status.images && status.images.length"
              class="kv-list"
            >
              <div
                v-for="img in status.images"
                :key="img.name"
                class="kv-row"
              >
                <span class="kv-label mono">{{ img.name }}</span>
                <span class="kv-value">{{ img.size | byteFormat }}</span>
              </div>
            </div>
            <div v-else class="kv-label">
              {{ $t("status.no_images") }}
            </div>
          </template>
        </NsInfoCard>
      </div>
    </div>

    <!-- Systemd Services -->
    <div
      v-if="status && status.services && status.services.length"
      class="bx--row card-grid mg-bottom-lg"
    >
      <div class="bx--col-lg-16">
        <h4>{{ $t("status.services") }}</h4>
      </div>
      <div
        v-for="service in status.services"
        :key="service.name"
        class="bx--col-md-4 bx--col-lg-4 bx--col-max-4"
      >
        <NsSystemdServiceCard
          light
          :serviceName="service.name"
          :active="service.active"
          :failed="service.failed"
          :enabled="service.enabled"
          :icon="Cube32"
          :failedLabel="$t('status.failed')"
          :activeLabel="$t('status.active')"
          :inactiveLabel="$t('status.inactive')"
          :enabledLabel="$t('common.enabled')"
          :disaledLabel="$t('common.disabled')"
        />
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
import Launch20 from "@carbon/icons-vue/es/launch/20";
import Renew20 from "@carbon/icons-vue/es/renew/20";
import ArrowRight20 from "@carbon/icons-vue/es/arrow--right/20";
import Application32 from "@carbon/icons-vue/es/application/32";
import EdgeNode32 from "@carbon/icons-vue/es/edge-node/32";
import Network_332 from "@carbon/icons-vue/es/network--3/32";
import VmdkDisk32 from "@carbon/icons-vue/es/vmdk-disk/32";
import EdgeCluster32 from "@carbon/icons-vue/es/edge-cluster/32";
import Cube32 from "@carbon/icons-vue/es/cube/32";

export default {
  name: "Status",
  components: {},
  mixins: [
    TaskService,
    UtilService,
    IconService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("status.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "status",
      },
      appName: "Proxmox VE",
      urlCheckInterval: null,
      Launch20,
      Renew20,
      ArrowRight20,
      Application32,
      EdgeNode32,
      Network_332,
      VmdkDisk32,
      EdgeCluster32,
      Cube32,
      status: null,
      config: null,
      networkConfig: null,
      zfsStatus: null,
      multinodeStatus: null,
      backupRepositories: [],
      backups: [],
      loading: {
        getStatus: false,
        getConfiguration: false,
        getNetworkConfig: false,
        getZfsStatus: false,
        getMultinodeStatus: false,
        listBackupRepositories: false,
        listBackups: false,
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "instanceLabel", "core", "firstLoadComplete"]),
    isRefreshing() {
      return (
        this.loading.getStatus ||
        this.loading.getConfiguration ||
        this.loading.getNetworkConfig ||
        this.loading.getZfsStatus ||
        this.loading.getMultinodeStatus
      );
    },
    pveLaunchUrl() {
      if (!this.config) {
        return "";
      }
      if (this.config.pve_url) {
        return this.config.pve_url;
      }
      if (this.config.fqdn) {
        return `https://${this.config.fqdn}`;
      }
      return "";
    },
  },
  watch: {
    instanceName: {
      immediate: true,
      handler(val) {
        if (val && this.core) {
          this.refreshAll();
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
    openProxmoxWebUi() {
      if (this.pveLaunchUrl) {
        window.open(this.pveLaunchUrl, "_blank", "noopener,noreferrer");
      }
    },
    goToPage(page) {
      if (this.core && this.instanceName) {
        this.goToAppPage(this.instanceName, page);
      } else {
        this.$router.push(`/${page}`);
      }
    },
    refreshAll() {
      if (!this.core || !this.instanceName) {
        return;
      }
      this.getStatus();
      this.getConfiguration();
      this.getNetworkConfig();
      this.getZfsStatus();
      this.getMultinodeStatus();
      this.listBackupRepositories();
    },
    async getStatus() {
      this.loading.getStatus = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `get-status-completed-${eventId}`,
        this.getStatusCompleted
      );
      this.core.$root.$once(
        `get-status-aborted-${eventId}`,
        this.getStatusAborted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "get-status",
          extra: {
            title: this.$t("action.get-status"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.getStatus = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t("action.get-status")}`
        );
      }
    },
    getStatusCompleted(taskContext, taskResult) {
      this.status = taskResult.output;
      this.loading.getStatus = false;
    },
    getStatusAborted(taskResult) {
      this.loading.getStatus = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("error.cannot_retrieve_module_info")
      );
    },
    async getConfiguration() {
      this.loading.getConfiguration = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `get-configuration-completed-${eventId}`,
        this.getConfigurationCompleted
      );
      this.core.$root.$once(
        `get-configuration-aborted-${eventId}`,
        this.getConfigurationAborted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "get-configuration",
          extra: {
            title: this.$t("action.get-configuration"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.getConfiguration = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.get-configuration"
          )}`
        );
      }
    },
    getConfigurationCompleted(taskContext, taskResult) {
      this.config = taskResult.output;
      this.loading.getConfiguration = false;
    },
    getConfigurationAborted(taskResult) {
      this.loading.getConfiguration = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("error.cannot_retrieve_configuration")
      );
    },
    async getNetworkConfig() {
      this.loading.getNetworkConfig = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `get-network-config-completed-${eventId}`,
        this.getNetworkConfigCompleted
      );
      this.core.$root.$once(
        `get-network-config-aborted-${eventId}`,
        this.getNetworkConfigAborted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "get-network-config",
          extra: {
            title: this.$t("action.get-network-config"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.getNetworkConfig = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.get-network-config"
          )}`
        );
      }
    },
    getNetworkConfigCompleted(taskContext, taskResult) {
      this.networkConfig = taskResult.output;
      this.loading.getNetworkConfig = false;
    },
    getNetworkConfigAborted(taskResult) {
      this.loading.getNetworkConfig = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("networking.cannot_load_network_config")
      );
    },
    async getZfsStatus() {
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
      this.zfsStatus = taskResult.output;
      this.loading.getZfsStatus = false;
    },
    getZfsStatusAborted(taskResult) {
      this.loading.getZfsStatus = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("storage_zfs.cannot_load_zfs_status")
      );
    },
    async getMultinodeStatus() {
      this.loading.getMultinodeStatus = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `get-multinode-status-completed-${eventId}`,
        this.getMultinodeStatusCompleted
      );
      this.core.$root.$once(
        `get-multinode-status-aborted-${eventId}`,
        this.getMultinodeStatusAborted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "get-multinode-status",
          extra: {
            title: this.$t("action.get-multinode-status"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.getMultinodeStatus = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.get-multinode-status"
          )}`
        );
      }
    },
    getMultinodeStatusCompleted(taskContext, taskResult) {
      this.multinodeStatus = taskResult.output;
      this.loading.getMultinodeStatus = false;
    },
    getMultinodeStatusAborted(taskResult) {
      this.loading.getMultinodeStatus = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("multinode.cannot_load_multinode_status")
      );
    },
    async listBackupRepositories() {
      this.loading.listBackupRepositories = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `list-backup-repositories-completed-${eventId}`,
        this.listBackupRepositoriesCompleted
      );
      this.core.$root.$once(
        `list-backup-repositories-aborted-${eventId}`,
        this.listBackupRepositoriesAborted
      );

      const res = await to(
        this.createClusterTaskForApp({
          action: "list-backup-repositories",
          extra: {
            title: this.$t("action.list-backup-repositories"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.listBackupRepositories = false;
      }
    },
    listBackupRepositoriesCompleted(taskContext, taskResult) {
      this.backupRepositories = taskResult.output || [];
      this.loading.listBackupRepositories = false;
      this.listBackups();
    },
    listBackupRepositoriesAborted() {
      this.loading.listBackupRepositories = false;
    },
    async listBackups() {
      this.loading.listBackups = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `list-backups-completed-${eventId}`,
        this.listBackupsCompleted
      );
      this.core.$root.$once(
        `list-backups-aborted-${eventId}`,
        this.listBackupsAborted
      );

      const res = await to(
        this.createClusterTaskForApp({
          action: "list-backups",
          extra: {
            title: this.$t("action.list-backups"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.listBackups = false;
      }
    },
    listBackupsCompleted(taskContext, taskResult) {
      this.backups =
        (taskResult.output && taskResult.output.backups) || [];
      this.loading.listBackups = false;
    },
    listBackupsAborted() {
      this.loading.listBackups = false;
    },
  },
};
</script>
