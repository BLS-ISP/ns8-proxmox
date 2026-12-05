<template>
  <div class="bx--grid bx--grid--full-width">
    <div class="bx--row">
      <div class="bx--col-lg-16 page-toolbar">
        <div>
          <h2>{{ $t("multinode.title") }}</h2>
          <p class="section-description mg-top-sm">
            {{ $t("multinode.subtitle") }}
          </p>
        </div>
        <div class="button-set-row mg-top-sm">
          <NsButton
            kind="secondary"
            :icon="Renew20"
            :loading="loading.getMultinodeStatus"
            :disabled="loading.getMultinodeStatus"
            @click="getMultinodeStatus"
          >
            {{ $t("status.refresh") }}
          </NsButton>
          <NsButton
            v-if="multinodeStatus && multinodeStatus.pdm_url"
            kind="tertiary"
            :icon="Launch20"
            @click="openPdmUrl"
          >
            {{ $t("multinode.open_pdm") }}
          </NsButton>
        </div>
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

    <!-- Local Node WireGuard & Overlay Summary + 2-Stage Architecture Cards -->
    <div class="bx--row card-grid mg-bottom-lg">
      <div class="bx--col-md-4 bx--col-lg-6 bx--col-max-6">
        <NsInfoCard
          light
          :title="$t('multinode.local_node_card_title')"
          :icon="EdgeNode32"
          :loading="loading.getMultinodeStatus && !multinodeStatus"
        >
          <template slot="content">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-label">{{ $t("common.node") }}</span>
                <span class="kv-value">
                  {{
                    multinodeStatus && multinodeStatus.local_node_id
                      ? `${$t("common.node")} ${multinodeStatus.local_node_id}`
                      : "-"
                  }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("multinode.local_wg_ip") }}</span>
                <span class="kv-value mono">
                  {{ (multinodeStatus && multinodeStatus.local_wg_ip) || "-" }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("status.pve_overlay_ip") }}</span>
                <span class="kv-value mono">
                  {{ (multinodeStatus && multinodeStatus.local_pve_ip) || "-" }}
                </span>
              </div>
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
            </div>
          </template>
        </NsInfoCard>
      </div>

      <div class="bx--col-md-4 bx--col-lg-5 bx--col-max-5">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <EdgeCluster20 />
            <h4>{{ $t("multinode.stage_lan_title") }}</h4>
            <span class="rtt-badge rtt-green">&lt; 10 ms</span>
          </div>
          <p class="section-description">
            {{ $t("multinode.stage_lan_description") }}
          </p>
        </cv-tile>
      </div>

      <div class="bx--col-md-4 bx--col-lg-5 bx--col-max-5">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <Globe20 />
            <h4>{{ $t("multinode.stage_wan_title") }}</h4>
            <span class="rtt-badge rtt-amber">&ge; 10 ms</span>
          </div>
          <p class="section-description">
            {{ $t("multinode.stage_wan_description") }}
          </p>
        </cv-tile>
      </div>
    </div>

    <!-- Peer NS8 WireGuard Nodes & Live Latency Telemetry -->
    <div class="bx--row">
      <div class="bx--col-lg-14">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <EdgeCluster20 />
            <h4>{{ $t("multinode.wg_peers_table_title") }}</h4>
          </div>
          <p class="section-description">
            {{ $t("multinode.wg_peers_table_description") }}
          </p>

          <NsInlineNotification
            v-if="!loading.getMultinodeStatus && peersList.length === 0"
            kind="info"
            :title="$t('multinode.no_peers_title')"
            :description="$t('multinode.no_peers_description')"
            :showCloseButton="false"
          />

          <cv-structured-list v-else-if="peersList.length > 0" condensed>
            <template slot="headings">
              <cv-structured-list-heading>
                {{ $t("common.node") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("multinode.col_wg_ip") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("multinode.col_pve_overlay_ip") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("multinode.col_rtt") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("multinode.col_recommendation") }}
              </cv-structured-list-heading>
              <cv-structured-list-heading>
                {{ $t("multinode.col_select") }}
              </cv-structured-list-heading>
            </template>
            <template slot="items">
              <cv-structured-list-item
                v-for="peer in peersList"
                :key="peer.node_id"
              >
                <cv-structured-list-data>
                  <strong>{{ $t("common.node") }} {{ peer.node_id }}</strong>
                </cv-structured-list-data>
                <cv-structured-list-data class="mono">
                  {{ peer.wg_ip }}
                </cv-structured-list-data>
                <cv-structured-list-data class="mono">
                  {{ peer.pve_overlay_ip }}
                </cv-structured-list-data>
                <cv-structured-list-data>
                  <span
                    v-if="!peer.reachable"
                    class="rtt-badge rtt-unreachable"
                  >
                    {{ $t("multinode.unreachable") }}
                  </span>
                  <span
                    v-else-if="Number(peer.rtt_ms) < 10"
                    class="rtt-badge rtt-green"
                  >
                    {{ Number(peer.rtt_ms).toFixed(1) }} ms (&lt; 10 ms)
                  </span>
                  <span v-else class="rtt-badge rtt-amber">
                    {{ Number(peer.rtt_ms).toFixed(1) }} ms (&ge; 10 ms)
                  </span>
                </cv-structured-list-data>
                <cv-structured-list-data>
                  <cv-tag
                    v-if="peer.recommended_mode === 'corosync-lan'"
                    kind="green"
                    :label="$t('multinode.recommend_corosync_lan')"
                  />
                  <cv-tag
                    v-else
                    kind="warm-gray"
                    :label="$t('multinode.recommend_wan_federation')"
                  />
                </cv-structured-list-data>
                <cv-structured-list-data>
                  <NsButton
                    kind="ghost"
                    size="small"
                    :icon="Connect20"
                    @click="selectPeerForConfig(peer)"
                  >
                    {{ $t("multinode.use_peer") }}
                  </NsButton>
                </cv-structured-list-data>
              </cv-structured-list-item>
            </template>
          </cv-structured-list>
        </cv-tile>
      </div>
    </div>

    <!-- Configure Multi-Node Topology Form -->
    <div class="bx--row">
      <div class="bx--col-lg-14">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <EdgeCluster20 />
            <h4>{{ $t("multinode.configure_topology_title") }}</h4>
          </div>

          <cv-form @submit.prevent="applyMultinodeConfig">
            <NsComboBox
              v-model="selectedMode"
              :title="$t('multinode.mode_select_label')"
              :label="$t('multinode.mode_select_placeholder')"
              :auto-filter="false"
              :auto-highlight="true"
              :options="modeOptions"
              :disabled="loading.configureMultinode"
            />

            <!-- Corosync High-Latency WAN Quorum Guard -->
            <NsInlineNotification
              v-if="isHighLatencyCorosyncSelected"
              kind="warning"
              :lowContrast="false"
              :title="$t('multinode.wan_corosync_guard_title')"
              :description="
                $t('multinode.wan_corosync_guard_description', {
                  rtt: selectedPeerRttDisplay,
                })
              "
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <template v-if="selectedMode === 'corosync-lan'">
              <NsTextInput
                v-model.trim="clusterName"
                :label="$t('multinode.cluster_name_label')"
                :placeholder="$t('multinode.cluster_name_placeholder')"
                :helper-text="$t('multinode.cluster_name_helper')"
                :invalid-message="error.cluster_name"
                :disabled="loading.configureMultinode"
                ref="cluster_name"
              />

              <NsTextInput
                v-model.trim="targetPeerPveIp"
                :label="$t('multinode.target_peer_ip_label')"
                placeholder="10.254.239.2"
                :helper-text="$t('multinode.target_peer_ip_helper')"
                :invalid-message="error.target_peer_pve_ip"
                :disabled="loading.configureMultinode"
                ref="target_peer_pve_ip"
              />

              <NsTextInput
                v-model.trim="joinFingerprint"
                :label="$t('multinode.join_fingerprint_label')"
                placeholder="AA:BB:CC:DD:..."
                :helper-text="$t('multinode.join_fingerprint_helper')"
                :disabled="loading.configureMultinode"
              />

              <NsTextInput
                v-model="joinTokenOrPassword"
                type="password"
                :label="$t('multinode.join_secret_label')"
                :helper-text="$t('multinode.join_secret_helper')"
                :disabled="loading.configureMultinode"
              />

              <NsToggle
                v-if="isHighLatencyCorosyncSelected"
                v-model="allowHighLatencyOverride"
                :label="$t('multinode.allow_high_latency_override_label')"
                value="allowHighLatencyOverride"
                :disabled="loading.configureMultinode"
              >
                <template slot="text-left">{{ $t("common.disabled") }}</template>
                <template slot="text-right">{{ $t("common.enabled") }}</template>
              </NsToggle>
            </template>

            <template v-else-if="selectedMode === 'wan-federation'">
              <NsInlineNotification
                kind="info"
                :title="$t('multinode.wan_federation_info_title')"
                :description="$t('multinode.wan_federation_info_description')"
                :showCloseButton="false"
                class="mg-bottom-md"
              />

              <NsTextInput
                v-model.trim="targetPeerPveIp"
                :label="$t('multinode.target_peer_ip_label')"
                placeholder="10.254.239.2"
                :helper-text="$t('multinode.wan_peer_ip_helper')"
                :invalid-message="error.target_peer_pve_ip"
                :disabled="loading.configureMultinode"
              />

              <NsTextInput
                v-model="joinTokenOrPassword"
                type="password"
                :label="$t('multinode.remote_api_token_label')"
                :helper-text="$t('multinode.remote_api_token_helper')"
                :disabled="loading.configureMultinode"
              />

              <NsTextInput
                v-model.trim="pdmUrl"
                :label="$t('multinode.pdm_url_label')"
                placeholder="https://pdm.example.org:8443"
                :helper-text="$t('multinode.pdm_url_helper')"
                :invalid-message="error.pdm_url"
                :disabled="loading.configureMultinode"
              />
            </template>

            <NsInlineNotification
              v-if="error.configureMultinode"
              kind="error"
              :title="$t('action.configure-multinode')"
              :description="error.configureMultinode"
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <div class="button-set-row">
              <NsButton
                kind="primary"
                :icon="Save20"
                :loading="loading.configureMultinode"
                :disabled="
                  loading.configureMultinode ||
                  (isHighLatencyCorosyncSelected && !allowHighLatencyOverride)
                "
                type="submit"
              >
                {{ $t("multinode.apply_multinode_config") }}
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
import Connect20 from "@carbon/icons-vue/es/connect/20";
import Launch20 from "@carbon/icons-vue/es/launch/20";
import EdgeNode32 from "@carbon/icons-vue/es/edge-node/32";
import EdgeCluster20 from "@carbon/icons-vue/es/edge-cluster/20";
import Globe20 from "@carbon/icons-vue/es/globe/20";

export default {
  name: "MultiNode",
  components: {
    EdgeCluster20,
    Globe20,
  },
  mixins: [
    TaskService,
    UtilService,
    IconService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("multinode.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "multi-node",
      },
      appName: "Proxmox VE",
      urlCheckInterval: null,
      Renew20,
      Save20,
      Connect20,
      Launch20,
      EdgeNode32,
      multinodeStatus: null,
      selectedMode: "standalone",
      clusterName: "ns8-pve",
      targetPeerPveIp: "",
      joinFingerprint: "",
      joinTokenOrPassword: "",
      pdmUrl: "",
      allowHighLatencyOverride: false,
      saveSuccessMessage: "",
      loading: {
        getMultinodeStatus: false,
        configureMultinode: false,
      },
      error: {
        cluster_name: "",
        target_peer_pve_ip: "",
        pdm_url: "",
        configureMultinode: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core"]),
    peersList() {
      return (this.multinodeStatus && this.multinodeStatus.peers) || [];
    },
    modeOptions() {
      return [
        {
          name: "standalone",
          label: this.$t("multinode.option_standalone"),
          value: "standalone",
        },
        {
          name: "corosync-lan",
          label: this.$t("multinode.option_corosync_lan"),
          value: "corosync-lan",
        },
        {
          name: "wan-federation",
          label: this.$t("multinode.option_wan_federation"),
          value: "wan-federation",
        },
      ];
    },
    matchedTargetPeer() {
      if (!this.targetPeerPveIp) {
        return null;
      }
      return (
        this.peersList.find(
          (p) =>
            p.pve_overlay_ip === this.targetPeerPveIp ||
            p.wg_ip === this.targetPeerPveIp
        ) || null
      );
    },
    isHighLatencyCorosyncSelected() {
      if (this.selectedMode !== "corosync-lan") {
        return false;
      }
      if (this.matchedTargetPeer && Number(this.matchedTargetPeer.rtt_ms) >= 10) {
        return true;
      }
      return false;
    },
    selectedPeerRttDisplay() {
      if (!this.matchedTargetPeer) {
        return "";
      }
      return `${Number(this.matchedTargetPeer.rtt_ms).toFixed(1)} ms`;
    },
  },
  watch: {
    instanceName: {
      immediate: true,
      handler(val) {
        if (val && this.core) {
          this.getMultinodeStatus();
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
    openPdmUrl() {
      if (this.multinodeStatus && this.multinodeStatus.pdm_url) {
        window.open(
          this.multinodeStatus.pdm_url,
          "_blank",
          "noopener,noreferrer"
        );
      }
    },
    selectPeerForConfig(peer) {
      this.targetPeerPveIp = peer.pve_overlay_ip || "";
      this.selectedMode = peer.recommended_mode || "wan-federation";
      this.allowHighLatencyOverride = false;
    },
    async getMultinodeStatus() {
      if (!this.core || !this.instanceName) {
        return;
      }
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
      const st = taskResult.output || {};
      this.multinodeStatus = st;
      if (st.mode) {
        this.selectedMode = st.mode;
      }
      if (st.cluster_name) {
        this.clusterName = st.cluster_name;
      }
      if (st.pdm_url) {
        this.pdmUrl = st.pdm_url;
      }
      this.loading.getMultinodeStatus = false;
    },
    getMultinodeStatusAborted(taskResult) {
      this.loading.getMultinodeStatus = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("multinode.cannot_load_multinode_status")
      );
    },
    validateMultinodeForm() {
      this.clearErrors();
      let ok = true;
      if (this.selectedMode === "corosync-lan" && !this.clusterName) {
        this.error.cluster_name = this.$t("common.required");
        ok = false;
      }
      if (this.pdmUrl && !/^https?:\/\/.+/.test(this.pdmUrl)) {
        this.error.pdm_url = this.$t("multinode.invalid_pdm_url");
        ok = false;
      }
      return ok;
    },
    async applyMultinodeConfig() {
      this.saveSuccessMessage = "";
      if (!this.validateMultinodeForm()) {
        return;
      }

      this.loading.configureMultinode = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `configure-multinode-completed-${eventId}`,
        this.configureMultinodeCompleted
      );
      this.core.$root.$once(
        `configure-multinode-aborted-${eventId}`,
        this.configureMultinodeAborted
      );
      this.core.$root.$once(
        `configure-multinode-validation-failed-${eventId}`,
        this.configureMultinodeValidationFailed
      );

      const modeVal = this.selectedMode || "standalone";
      const clusterNameVal = this.clusterName || "";
      const peerIpVal = this.targetPeerPveIp || "";
      const fingerprintVal = this.joinFingerprint || "";
      const secretVal = this.joinTokenOrPassword || "";
      const pdmUrlVal = this.pdmUrl || "";
      const overrideVal = Boolean(this.allowHighLatencyOverride);

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "configure-multinode",
          data: {
            mode: modeVal,
            cluster_name: clusterNameVal,
            target_peer_pve_ip: peerIpVal,
            join_fingerprint: fingerprintVal,
            join_token_or_password: secretVal,
            pdm_url: pdmUrlVal,
            allow_high_latency_override: overrideVal,
          },
          extra: {
            title: this.$t("action.configure-multinode"),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.configureMultinode = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.configure-multinode"
          )}`
        );
      }
    },
    configureMultinodeCompleted(taskContext, taskResult) {
      this.loading.configureMultinode = false;
      const out = (taskResult && taskResult.output) || {};
      this.joinTokenOrPassword = "";
      this.saveSuccessMessage = this.$t("multinode.multinode_saved_message", {
        mode: out.mode || this.selectedMode,
      });
      this.getMultinodeStatus();
    },
    configureMultinodeAborted(taskResult) {
      this.loading.configureMultinode = false;
      this.error.configureMultinode = this.$t("error.generic_error");
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("action.configure-multinode")
      );
    },
    configureMultinodeValidationFailed(validationErrors) {
      this.loading.configureMultinode = false;
      for (const validationError of validationErrors) {
        const msg = this.getI18nStringWithFallback(
          "multinode.validation_" + validationError.error,
          "error." + validationError.error,
          this.core
        );
        this.error.configureMultinode = msg;
      }
    },
  },
};
</script>

<style scoped lang="scss">
.rtt-badge {
  display: inline-flex;
  align-items: center;
  padding: 0.15rem 0.6rem;
  border-radius: 999px;
  font-size: 0.75rem;
  font-weight: 600;
  font-family: "IBM Plex Mono", monospace;
}

.rtt-green {
  background-color: #defbe6;
  color: #0e6027;
  border: 1px solid #42be65;
}

.rtt-amber {
  background-color: #fcf4d6;
  color: #684e00;
  border: 1px solid #f1c21b;
}

.rtt-unreachable {
  background-color: #ffd7d9;
  color: #a2191f;
  border: 1px solid #fa4d56;
}
</style>
