<template>
  <div class="bx--grid bx--grid--full-width">
    <div class="bx--row">
      <div class="bx--col-lg-16 page-toolbar">
        <div>
          <h2>{{ $t("networking.title") }}</h2>
          <p class="section-description mg-top-sm">
            {{ $t("networking.subtitle") }}
          </p>
        </div>
        <NsButton
          kind="secondary"
          :icon="Renew20"
          :loading="loading.getNetworkConfig"
          :disabled="loading.getNetworkConfig"
          @click="getNetworkConfig"
        >
          {{ $t("status.refresh") }}
        </NsButton>
      </div>
    </div>

    <!-- Live Dead-Man's-Switch Rollback Countdown Banner -->
    <div v-if="isRollbackPending" class="bx--row mg-bottom-md">
      <div class="bx--col-lg-14">
        <NsInlineNotification
          kind="warning"
          :lowContrast="false"
          :title="$t('networking.rollback_pending_title')"
          :description="
            $t('networking.rollback_pending_countdown', {
              bridge: networkConfig.bridge_name || 'br-pve0',
              seconds: remainingSeconds,
            })
          "
          :actionLabel="$t('networking.confirm_connection')"
          :loadingAction="loading.confirmLanBridge"
          @action="confirmLanBridge"
          :showCloseButton="false"
        />
      </div>
    </div>

    <div v-if="actionSuccessMessage" class="bx--row mg-bottom-md">
      <div class="bx--col-lg-14">
        <NsInlineNotification
          kind="success"
          :title="$t('common.saved')"
          :description="actionSuccessMessage"
          :showCloseButton="true"
          @close="actionSuccessMessage = ''"
        />
      </div>
    </div>

    <!-- Architecture explanation: NAT default vs Real Host-LAN-Bridge (NS8 Samba AD reachability) -->
    <div class="bx--row card-grid mg-bottom-lg">
      <div class="bx--col-md-4 bx--col-lg-7 bx--col-max-7">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <Security20 />
            <h4>{{ $t("networking.stage1_nat_title") }}</h4>
            <cv-tag
              v-if="networkConfig && networkConfig.mode === 'nat'"
              kind="blue"
              :label="$t('common.active')"
            />
          </div>
          <p class="section-description">
            {{ $t("networking.stage1_nat_description") }}
          </p>
        </cv-tile>
      </div>

      <div class="bx--col-md-4 bx--col-lg-7 bx--col-max-7">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <Network_320 />
            <h4>{{ $t("networking.stage2_bridge_title") }}</h4>
            <cv-tag
              v-if="networkConfig && networkConfig.mode === 'lan-bridge'"
              kind="green"
              :label="$t('common.active')"
            />
          </div>
          <p class="section-description">
            {{ $t("networking.stage2_bridge_description") }}
          </p>
        </cv-tile>
      </div>
    </div>

    <!-- Cloud / Hetzner / OVH MAC-Filter Warning -->
    <div class="bx--row mg-bottom-md">
      <div class="bx--col-lg-14">
        <NsInlineNotification
          kind="warning"
          :title="$t('networking.cloud_mac_warning_title')"
          :description="$t('networking.cloud_mac_warning_description')"
          :showCloseButton="false"
        />
      </div>
    </div>

    <!-- Host NIC Table & Bridge Configuration Form -->
    <div class="bx--row">
      <div class="bx--col-lg-14">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <Network_320 />
            <h4>{{ $t("networking.bridge_configuration_title") }}</h4>
          </div>

          <cv-skeleton-text
            v-if="loading.getNetworkConfig && !networkConfig"
            :paragraph="true"
            :line-count="6"
          />

          <template v-else>
            <!-- Host Network Interfaces Overview -->
            <div v-if="interfacesList.length" class="mg-bottom-lg">
              <h5 class="mg-bottom-sm">
                {{ $t("networking.detected_host_interfaces") }}
              </h5>
              <cv-structured-list condensed>
                <template slot="headings">
                  <cv-structured-list-heading>
                    {{ $t("networking.col_interface") }}
                  </cv-structured-list-heading>
                  <cv-structured-list-heading>
                    {{ $t("networking.col_ipv4") }}
                  </cv-structured-list-heading>
                  <cv-structured-list-heading>
                    {{ $t("networking.col_mac") }}
                  </cv-structured-list-heading>
                  <cv-structured-list-heading>
                    {{ $t("networking.col_state") }}
                  </cv-structured-list-heading>
                </template>
                <template slot="items">
                  <cv-structured-list-item
                    v-for="iface in interfacesList"
                    :key="iface.name"
                  >
                    <cv-structured-list-data class="mono">
                      <strong>{{ iface.name }}</strong>
                      <cv-tag
                        v-if="iface.is_default_gw"
                        kind="warm-gray"
                        :label="$t('networking.default_gateway_nic')"
                      />
                    </cv-structured-list-data>
                    <cv-structured-list-data class="mono">
                      {{ iface.ipv4 || "-" }}
                    </cv-structured-list-data>
                    <cv-structured-list-data class="mono">
                      {{ iface.mac || "-" }}
                    </cv-structured-list-data>
                    <cv-structured-list-data>
                      <cv-tag
                        :kind="
                          String(iface.operstate).toUpperCase() === 'UP'
                            ? 'green'
                            : 'gray'
                        "
                        :label="iface.operstate || 'UNKNOWN'"
                      />
                    </cv-structured-list-data>
                  </cv-structured-list-item>
                </template>
              </cv-structured-list>
            </div>

            <cv-form @submit.prevent="applyLanBridgeConfig">
              <NsToggle
                v-model="enableLanBridge"
                :label="$t('networking.enable_lan_bridge_label')"
                value="enableLanBridge"
                :disabled="loading.configureLanBridge || isRollbackPending"
              >
                <template slot="text-left">
                  {{ $t("networking.mode_nat") }}
                </template>
                <template slot="text-right">
                  {{ $t("networking.mode_lan_bridge") }}
                </template>
              </NsToggle>

              <template v-if="enableLanBridge">
                <NsComboBox
                  v-model="selectedHostNic"
                  :title="$t('networking.host_nic_label')"
                  :label="$t('networking.host_nic_placeholder')"
                  :invalid-message="error.host_nic"
                  :auto-filter="true"
                  :auto-highlight="true"
                  :options="hostNicOptions"
                  :disabled="loading.configureLanBridge || isRollbackPending"
                  ref="host_nic"
                />

                <NsTextInput
                  v-model.trim="rollbackTimeoutSec"
                  type="number"
                  :label="$t('networking.rollback_timeout_label')"
                  :helper-text="$t('networking.rollback_timeout_helper')"
                  :invalid-message="error.rollback_timeout_sec"
                  :disabled="loading.configureLanBridge || isRollbackPending"
                  ref="rollback_timeout_sec"
                />
              </template>

              <NsInlineNotification
                v-if="error.configureLanBridge"
                kind="error"
                :title="$t('action.configure-lan-bridge')"
                :description="error.configureLanBridge"
                :showCloseButton="false"
                class="mg-bottom-md"
              />

              <div class="button-set-row">
                <NsButton
                  kind="primary"
                  :icon="Save20"
                  :loading="loading.configureLanBridge"
                  :disabled="loading.configureLanBridge || isRollbackPending"
                  type="submit"
                >
                  {{
                    enableLanBridge
                      ? $t("networking.apply_bridge_with_rollback")
                      : $t("networking.restore_nat_mode")
                  }}
                </NsButton>

                <NsButton
                  v-if="isRollbackPending"
                  kind="tertiary"
                  :icon="Checkmark20"
                  :loading="loading.confirmLanBridge"
                  :disabled="loading.confirmLanBridge"
                  type="button"
                  @click="confirmLanBridge"
                >
                  {{ $t("networking.confirm_connection") }} ({{
                    remainingSeconds
                  }}s)
                </NsButton>
              </div>
            </cv-form>
          </template>
        </cv-tile>
      </div>
    </div>

    <!-- Confirmation Modal during active 60s Dead-Man's-Switch -->
    <NsModal
      size="default"
      :visible="isConfirmModalVisible"
      :primary-button-disabled="loading.confirmLanBridge"
      @modal-hidden="isModalDismissed = true"
      @primary-click="confirmLanBridge"
    >
      <template slot="title">
        {{ $t("networking.rollback_pending_title") }}
      </template>
      <template slot="content">
        <p class="mg-bottom-md">
          {{
            $t("networking.modal_rollback_explanation", {
              bridge: (networkConfig && networkConfig.bridge_name) || "br-pve0",
              nic:
                (networkConfig && networkConfig.bridged_nic) || selectedHostNic,
            })
          }}
        </p>
        <div class="countdown-box">
          <span class="countdown-number">{{ remainingSeconds }}s</span>
          <span class="countdown-caption">
            {{ $t("networking.seconds_until_auto_rollback") }}
          </span>
        </div>
      </template>
      <template slot="secondary-button">
        {{ $t("common.close") }}
      </template>
      <template slot="primary-button">
        {{ $t("networking.confirm_connection") }}
      </template>
    </NsModal>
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
import Checkmark20 from "@carbon/icons-vue/es/checkmark/20";
import Network_320 from "@carbon/icons-vue/es/network--3/20";
import Security20 from "@carbon/icons-vue/es/security/20";

export default {
  name: "Networking",
  components: {
    Network_320,
    Security20,
  },
  mixins: [
    TaskService,
    UtilService,
    IconService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("networking.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "networking",
      },
      appName: "Proxmox VE",
      urlCheckInterval: null,
      countdownTimer: null,
      nowEpoch: Math.floor(Date.now() / 1000),
      isModalDismissed: false,
      Renew20,
      Save20,
      Checkmark20,
      networkConfig: null,
      enableLanBridge: false,
      selectedHostNic: "",
      rollbackTimeoutSec: "60",
      actionSuccessMessage: "",
      loading: {
        getNetworkConfig: false,
        configureLanBridge: false,
        confirmLanBridge: false,
      },
      error: {
        host_nic: "",
        rollback_timeout_sec: "",
        configureLanBridge: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core"]),
    interfacesList() {
      return (this.networkConfig && this.networkConfig.interfaces) || [];
    },
    hostNicOptions() {
      return this.interfacesList.map((iface) => ({
        name: iface.name,
        label: `${iface.name} — ${iface.ipv4 || "no IPv4"} (${
          iface.mac || "no MAC"
        })`,
        value: iface.name,
      }));
    },
    isRollbackPending() {
      return Boolean(
        this.networkConfig && this.networkConfig.rollback_pending === true
      );
    },
    remainingSeconds() {
      if (
        !this.networkConfig ||
        !this.networkConfig.rollback_pending ||
        !this.networkConfig.rollback_deadline_epoch
      ) {
        return 0;
      }
      return Math.max(
        0,
        Number(this.networkConfig.rollback_deadline_epoch) - this.nowEpoch
      );
    },
    isConfirmModalVisible() {
      return this.isRollbackPending && !this.isModalDismissed;
    },
  },
  watch: {
    instanceName: {
      immediate: true,
      handler(val) {
        if (val && this.core) {
          this.getNetworkConfig();
        }
      },
    },
  },
  created() {
    this.startCountdownTicker();
  },
  beforeDestroy() {
    if (this.countdownTimer) {
      clearInterval(this.countdownTimer);
    }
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
    startCountdownTicker() {
      if (this.countdownTimer) {
        clearInterval(this.countdownTimer);
      }
      this.countdownTimer = setInterval(() => {
        const prevRemaining = this.remainingSeconds;
        this.nowEpoch = Math.floor(Date.now() / 1000);
        if (
          this.isRollbackPending &&
          prevRemaining > 0 &&
          this.remainingSeconds === 0
        ) {
          // Dead-man's-switch deadline elapsed: refresh network config to reflect auto-rollback
          setTimeout(() => {
            this.getNetworkConfig();
          }, 1500);
        }
      }, 1000);
    },
    async getNetworkConfig() {
      if (!this.core || !this.instanceName) {
        return;
      }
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
      const data = taskResult.output || {};
      this.networkConfig = data;
      this.nowEpoch = Math.floor(Date.now() / 1000);
      this.enableLanBridge = data.mode === "lan-bridge" || Boolean(data.rollback_pending);
      if (data.bridged_nic) {
        this.selectedHostNic = data.bridged_nic;
      } else if (!this.selectedHostNic && Array.isArray(data.interfaces) && data.interfaces.length > 0) {
        const defaultGwNic = data.interfaces.find((i) => i.is_default_gw);
        this.selectedHostNic = defaultGwNic
          ? defaultGwNic.name
          : data.interfaces[0].name;
      }
      if (data.rollback_pending) {
        this.isModalDismissed = false;
      }
      this.loading.getNetworkConfig = false;
    },
    getNetworkConfigAborted(taskResult) {
      this.loading.getNetworkConfig = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("networking.cannot_load_network_config")
      );
    },
    validateBridgeForm() {
      this.clearErrors();
      if (!this.enableLanBridge) {
        return true;
      }
      let ok = true;
      if (!this.selectedHostNic) {
        this.error.host_nic = this.$t("common.required");
        ok = false;
      }
      const timeoutNum = parseInt(this.rollbackTimeoutSec, 10);
      if (isNaN(timeoutNum) || timeoutNum < 15 || timeoutNum > 300) {
        this.error.rollback_timeout_sec = this.$t(
          "networking.invalid_rollback_timeout"
        );
        ok = false;
      }
      return ok;
    },
    async applyLanBridgeConfig() {
      this.actionSuccessMessage = "";
      if (!this.validateBridgeForm()) {
        return;
      }

      this.loading.configureLanBridge = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `configure-lan-bridge-completed-${eventId}`,
        this.configureLanBridgeCompleted
      );
      this.core.$root.$once(
        `configure-lan-bridge-aborted-${eventId}`,
        this.configureLanBridgeAborted
      );
      this.core.$root.$once(
        `configure-lan-bridge-validation-failed-${eventId}`,
        this.configureLanBridgeValidationFailed
      );

      const enabledFlag = Boolean(this.enableLanBridge);
      const nicName = enabledFlag
        ? this.selectedHostNic
        : (this.networkConfig && this.networkConfig.bridged_nic) ||
          this.selectedHostNic ||
          "eth0";
      const timeoutSec = parseInt(this.rollbackTimeoutSec, 10) || 60;

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "configure-lan-bridge",
          data: {
            enabled: enabledFlag,
            host_nic: nicName,
            rollback_timeout_sec: timeoutSec,
          },
          extra: {
            title: this.$t("action.configure-lan-bridge"),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.configureLanBridge = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.configure-lan-bridge"
          )}`
        );
      }
    },
    configureLanBridgeCompleted(taskContext, taskResult) {
      this.loading.configureLanBridge = false;
      const out = (taskResult && taskResult.output) || {};
      if (out.status === "pending_confirmation") {
        this.nowEpoch = Math.floor(Date.now() / 1000);
        this.isModalDismissed = false;
        if (this.networkConfig) {
          this.networkConfig.rollback_pending = true;
          this.networkConfig.bridge_name = out.bridge_name || "br-pve0";
          this.networkConfig.rollback_deadline_epoch =
            out.rollback_deadline_epoch || this.nowEpoch + 60;
        }
      } else {
        this.actionSuccessMessage = this.$t("networking.nat_restored_message");
      }
      this.getNetworkConfig();
    },
    configureLanBridgeAborted(taskResult) {
      this.loading.configureLanBridge = false;
      this.error.configureLanBridge = this.$t("error.generic_error");
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("action.configure-lan-bridge")
      );
    },
    configureLanBridgeValidationFailed(validationErrors) {
      this.loading.configureLanBridge = false;
      for (const validationError of validationErrors) {
        const param = validationError.parameter || validationError.field;
        const msg = this.getI18nStringWithFallback(
          "networking.validation_" + validationError.error,
          "error." + validationError.error,
          this.core
        );
        if (param === "host_nic") {
          this.error.host_nic = msg;
        } else if (param === "rollback_timeout_sec") {
          this.error.rollback_timeout_sec = msg;
        } else {
          this.error.configureLanBridge = msg;
        }
      }
    },
    async confirmLanBridge() {
      this.loading.confirmLanBridge = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `confirm-lan-bridge-completed-${eventId}`,
        this.confirmLanBridgeCompleted
      );
      this.core.$root.$once(
        `confirm-lan-bridge-aborted-${eventId}`,
        this.confirmLanBridgeAborted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "confirm-lan-bridge",
          data: {},
          extra: {
            title: this.$t("action.confirm-lan-bridge"),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.confirmLanBridge = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.confirm-lan-bridge"
          )}`
        );
      }
    },
    confirmLanBridgeCompleted(taskContext, taskResult) {
      this.loading.confirmLanBridge = false;
      this.isModalDismissed = true;
      const out = (taskResult && taskResult.output) || {};
      this.actionSuccessMessage = this.$t("networking.bridge_confirmed_message", {
        bridge: out.bridge_name || "br-pve0",
      });
      this.getNetworkConfig();
    },
    confirmLanBridgeAborted(taskResult) {
      this.loading.confirmLanBridge = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("action.confirm-lan-bridge")
      );
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/variables";

.countdown-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 1.25rem;
  background-color: #fff8e1;
  border: 1px solid #f1c21b;
  border-radius: 4px;
}

.countdown-number {
  font-size: 2.25rem;
  font-weight: 700;
  font-family: "IBM Plex Mono", monospace;
  color: #161616;
}

.countdown-caption {
  margin-top: 0.25rem;
  font-size: 0.875rem;
  color: #525252;
}
</style>
