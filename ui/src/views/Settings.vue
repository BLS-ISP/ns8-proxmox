<template>
  <div class="bx--grid bx--grid--full-width">
    <div class="bx--row">
      <div class="bx--col-lg-16 page-toolbar">
        <div>
          <h2>{{ $t("settings.title") }}</h2>
          <p class="section-description mg-top-sm">
            {{ $t("settings.subtitle") }}
          </p>
        </div>
      </div>
    </div>

    <div v-if="saveSuccessMessage" class="bx--row mg-bottom-md">
      <div class="bx--col-lg-12">
        <NsInlineNotification
          kind="success"
          :title="$t('common.saved')"
          :description="saveSuccessMessage"
          :showCloseButton="true"
          @close="saveSuccessMessage = ''"
        />
      </div>
    </div>

    <!-- Section 1: Traefik HTTPS Route, noVNC WebSockets & Emergency Port -->
    <div class="bx--row">
      <div class="bx--col-lg-12">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <Globe20 />
            <h4>{{ $t("settings.traefik_and_access_title") }}</h4>
          </div>
          <p class="section-description">
            {{ $t("settings.traefik_and_access_description") }}
          </p>

          <cv-skeleton-text
            v-if="loading.getConfiguration"
            :paragraph="true"
            :line-count="5"
          />

          <cv-form v-else @submit.prevent="saveModuleSettings">
            <NsTextInput
              v-model.trim="fqdn"
              :label="$t('settings.fqdn_label')"
              :placeholder="$t('settings.fqdn_placeholder')"
              :helper-text="$t('settings.fqdn_helper')"
              :invalid-message="error.fqdn"
              :disabled="loading.configureModule"
              ref="fqdn"
            />

            <NsToggle
              v-model="isLetsEncryptEnabled"
              :label="$t('settings.lets_encrypt_label')"
              value="letsEncrypt"
              :disabled="loading.configureModule"
            >
              <template slot="tooltip">
                <span>{{ $t("settings.lets_encrypt_tooltip") }}</span>
              </template>
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsToggle
              v-model="isHttpToHttpsEnabled"
              :label="$t('settings.http2https_label')"
              value="http2https"
              :disabled="loading.configureModule"
            >
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsToggle
              v-model="isEmergencyPortEnabled"
              :label="$t('settings.emergency_port_label')"
              value="emergencyPort"
              :disabled="loading.configureModule"
            >
              <template slot="tooltip">
                <span>{{ $t("settings.emergency_port_tooltip") }}</span>
              </template>
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsInlineNotification
              v-if="isEmergencyPortEnabled"
              kind="warning"
              :title="$t('settings.emergency_port_warning_title')"
              :description="$t('settings.emergency_port_warning_description')"
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <div class="root-password-block mg-top-md mg-bottom-md">
              <div class="root-password-header mg-bottom-sm">
                <span class="root-password-title">
                  {{ $t("settings.root_password_section_label") }}
                </span>
                <cv-tag
                  v-if="isRootPasswordConfigured"
                  kind="green"
                  :label="$t('settings.root_password_configured_badge')"
                />
                <cv-tag
                  v-else
                  kind="gray"
                  :label="$t('settings.root_password_not_set_badge')"
                />
              </div>

              <NsTextInput
                v-model="rootPassword"
                type="password"
                :label="$t('settings.root_password_label')"
                :placeholder="$t('settings.root_password_placeholder')"
                :helper-text="$t('settings.root_password_helper')"
                :invalid-message="error.root_password"
                :disabled="loading.configureModule"
                autocomplete="new-password"
                ref="root_password"
              />
            </div>

            <NsInlineNotification
              v-if="error.configureModule"
              kind="error"
              :title="$t('action.configure-module')"
              :description="error.configureModule"
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <div class="button-set-row">
              <NsButton
                kind="primary"
                :icon="Save20"
                :loading="loading.configureModule"
                :disabled="loading.configureModule || loading.getConfiguration"
                type="submit"
              >
                {{ $t("settings.save_settings") }}
              </NsButton>
            </div>
          </cv-form>
        </cv-tile>
      </div>
    </div>

    <!-- Section 2: 1-Click NS8 User Domain (Samba AD / OpenLDAP) Proxmox Realm Binding -->
    <div class="bx--row">
      <div class="bx--col-lg-12">
        <cv-tile light class="section-tile">
          <div class="section-header">
            <Events20 />
            <h4>{{ $t("settings.user_domain_title") }}</h4>
          </div>
          <p class="section-description">
            {{ $t("settings.user_domain_description") }}
          </p>

          <cv-skeleton-text
            v-if="loading.getConfiguration || loading.listUserDomains"
            :paragraph="true"
            :line-count="4"
          />

          <cv-form v-else @submit.prevent="syncUserDomain">
            <NsToggle
              v-model="isAdSyncEnabled"
              :label="$t('settings.enable_ad_sync_label')"
              value="enableAdSync"
              :disabled="loading.syncUserDomain"
            >
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <NsComboBox
              v-model="selectedDomain"
              :title="$t('settings.user_domain_select_title')"
              :label="$t('settings.user_domain_select_placeholder')"
              :invalid-message="error.domain"
              :auto-filter="true"
              :auto-highlight="true"
              :options="userDomainOptions"
              :disabled="loading.syncUserDomain"
              ref="domain"
            />

            <NsInlineNotification
              v-if="userDomainOptions.length === 0"
              kind="info"
              :title="$t('settings.no_user_domains_title')"
              :description="$t('settings.no_user_domains_description')"
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <NsToggle
              v-if="isAdSyncEnabled"
              v-model="isDefaultRealm"
              :label="$t('settings.default_realm_label')"
              value="defaultRealm"
              :disabled="loading.syncUserDomain"
            >
              <template slot="tooltip">
                <span>{{ $t("settings.default_realm_tooltip") }}</span>
              </template>
              <template slot="text-left">{{ $t("common.disabled") }}</template>
              <template slot="text-right">{{ $t("common.enabled") }}</template>
            </NsToggle>

            <template v-if="isAdSyncEnabled">
              <NsTextInput
                v-model.trim="adminUsers"
                :label="$t('settings.admin_users_label')"
                :placeholder="$t('settings.admin_users_placeholder')"
                :helper-text="$t('settings.admin_users_helper')"
                :invalid-message="error.admin_users"
                :disabled="loading.syncUserDomain"
                ref="admin_users"
              />

              <NsTextInput
                v-model.trim="adminGroups"
                :label="$t('settings.admin_groups_label')"
                :placeholder="$t('settings.admin_groups_placeholder')"
                :helper-text="$t('settings.admin_groups_helper')"
                :invalid-message="error.admin_groups"
                :disabled="loading.syncUserDomain"
                ref="admin_groups"
              />
            </template>

            <NsInlineNotification
              v-if="error.syncUserDomain"
              kind="error"
              :title="$t('action.sync-user-domain')"
              :description="error.syncUserDomain"
              :showCloseButton="false"
              class="mg-bottom-md"
            />

            <div class="button-set-row">
              <NsButton
                kind="secondary"
                :icon="Connect20"
                :loading="loading.syncUserDomain"
                :disabled="loading.syncUserDomain || loading.getConfiguration"
                type="submit"
              >
                {{ $t("settings.apply_realm_sync") }}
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
import Save20 from "@carbon/icons-vue/es/save/20";
import Connect20 from "@carbon/icons-vue/es/connect/20";
import Globe20 from "@carbon/icons-vue/es/globe/20";
import Events20 from "@carbon/icons-vue/es/events/20";

export default {
  name: "Settings",
  components: {
    Globe20,
    Events20,
  },
  mixins: [
    TaskService,
    UtilService,
    IconService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("settings.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "settings",
      },
      appName: "Proxmox VE",
      urlCheckInterval: null,
      Save20,
      Connect20,
      fqdn: "",
      isLetsEncryptEnabled: false,
      isHttpToHttpsEnabled: true,
      isEmergencyPortEnabled: false,
      rootPassword: "",
      isRootPasswordConfigured: false,
      isAdSyncEnabled: false,
      selectedDomain: "",
      isDefaultRealm: false,
      adminUsers: "",
      adminGroups: "Domain Admins,admins,administrators",
      userDomainOptions: [],
      saveSuccessMessage: "",
      loading: {
        getConfiguration: false,
        configureModule: false,
        listUserDomains: false,
        syncUserDomain: false,
      },
      error: {
        fqdn: "",
        root_password: "",
        domain: "",
        admin_users: "",
        admin_groups: "",
        configureModule: "",
        syncUserDomain: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core"]),
  },
  watch: {
    instanceName: {
      immediate: true,
      handler(val) {
        if (val && this.core) {
          this.getConfiguration();
          this.listUserDomains();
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
      const cfg = taskResult.output || {};
      this.fqdn = cfg.fqdn || "";
      this.isLetsEncryptEnabled = Boolean(cfg.lets_encrypt);
      this.isHttpToHttpsEnabled =
        typeof cfg.http2https === "boolean" ? cfg.http2https : true;
      this.isEmergencyPortEnabled = Boolean(cfg.emergency_port_enabled);
      this.isRootPasswordConfigured = Boolean(cfg.root_password_configured);
      this.isAdSyncEnabled = Boolean(cfg.ad_sync_enabled);
      if (cfg.user_domain) {
        this.selectedDomain = cfg.user_domain;
      }
      if (typeof cfg.admin_users === "string") {
        this.adminUsers = cfg.admin_users;
      }
      if (typeof cfg.admin_groups === "string" && cfg.admin_groups.trim() !== "") {
        this.adminGroups = cfg.admin_groups;
      }
      this.loading.getConfiguration = false;
    },
    getConfigurationAborted(taskResult) {
      this.loading.getConfiguration = false;
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("error.cannot_retrieve_configuration")
      );
    },
    async listUserDomains() {
      this.loading.listUserDomains = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `list-user-domains-completed-${eventId}`,
        this.listUserDomainsCompleted
      );
      this.core.$root.$once(
        `list-user-domains-aborted-${eventId}`,
        this.listUserDomainsAborted
      );

      const res = await to(
        this.createClusterTaskForApp({
          action: "list-user-domains",
          extra: {
            title: this.$t("action.list-user-domains"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.listUserDomains = false;
      }
    },
    listUserDomainsCompleted(taskContext, taskResult) {
      const domains = (taskResult.output && taskResult.output.domains) || [];
      this.userDomainOptions = domains.map((d) => ({
        name: d.name,
        label: `${d.name} (${d.schema === "ad" ? "Samba AD" : "OpenLDAP"})`,
        value: d.name,
      }));
      if (!this.selectedDomain && this.userDomainOptions.length === 1) {
        this.selectedDomain = this.userDomainOptions[0].value;
      }
      this.loading.listUserDomains = false;
    },
    listUserDomainsAborted() {
      this.loading.listUserDomains = false;
    },
    validateSettingsForm() {
      this.clearErrors();
      let isValidationOk = true;
      if (!this.fqdn) {
        this.error.fqdn = this.$t("common.required");
        this.focusElement("fqdn");
        isValidationOk = false;
      } else if (!/^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/.test(this.fqdn)) {
        this.error.fqdn = this.$t("settings.invalid_fqdn");
        this.focusElement("fqdn");
        isValidationOk = false;
      }
      return isValidationOk;
    },
    async saveModuleSettings() {
      this.saveSuccessMessage = "";
      if (!this.validateSettingsForm()) {
        return;
      }

      this.loading.configureModule = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `configure-module-completed-${eventId}`,
        this.configureModuleCompleted
      );
      this.core.$root.$once(
        `configure-module-aborted-${eventId}`,
        this.configureModuleAborted
      );
      this.core.$root.$once(
        `configure-module-validation-failed-${eventId}`,
        this.configureModuleValidationFailed
      );

      const fqdnValue = this.fqdn;
      const rootPasswordValue = this.rootPassword || "";
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "configure-module",
          data: {
            fqdn: fqdnValue,
            lets_encrypt: this.isLetsEncryptEnabled,
            http2https: this.isHttpToHttpsEnabled,
            emergency_port_enabled: this.isEmergencyPortEnabled,
            root_password: rootPasswordValue,
          },
          extra: {
            title: this.$t("settings.instance_configuration", {
              instance: this.instanceName,
            }),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.configureModule = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.configure-module"
          )}`
        );
      }
    },
    configureModuleCompleted() {
      this.loading.configureModule = false;
      this.rootPassword = "";
      this.saveSuccessMessage = this.$t("settings.settings_saved_message");
      this.getConfiguration();
    },
    configureModuleAborted(taskResult) {
      this.loading.configureModule = false;
      this.error.configureModule = this.$t("error.generic_error");
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("action.configure-module")
      );
    },
    configureModuleValidationFailed(validationErrors) {
      this.loading.configureModule = false;
      let focusAlreadySet = false;
      for (const validationError of validationErrors) {
        const param = validationError.parameter || validationError.field;
        const i18nError = this.getI18nStringWithFallback(
          "settings.validation_" + validationError.error,
          "error." + validationError.error,
          this.core
        );
        if (param === "fqdn") {
          this.error.fqdn = i18nError;
          if (!focusAlreadySet) {
            this.focusElement("fqdn");
            focusAlreadySet = true;
          }
        } else if (param === "root_password") {
          this.error.root_password = i18nError;
        } else {
          this.error.configureModule = i18nError;
        }
      }
    },
    async syncUserDomain() {
      this.saveSuccessMessage = "";
      this.error.domain = "";
      this.error.syncUserDomain = "";

      if (!this.selectedDomain) {
        this.error.domain = this.$t("common.required");
        return;
      }

      this.loading.syncUserDomain = true;
      const eventId = this.getUuid();
      this.core.$root.$once(
        `sync-user-domain-completed-${eventId}`,
        this.syncUserDomainCompleted
      );
      this.core.$root.$once(
        `sync-user-domain-aborted-${eventId}`,
        this.syncUserDomainAborted
      );
      this.core.$root.$once(
        `sync-user-domain-validation-failed-${eventId}`,
        this.syncUserDomainValidationFailed
      );

      const domainValue = this.selectedDomain;
      const adminUsersValue = this.adminUsers || "";
      const adminGroupsValue =
        this.adminGroups || "Domain Admins,admins,administrators";
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "sync-user-domain",
          data: {
            domain: domainValue,
            enable: this.isAdSyncEnabled,
            default_realm: this.isDefaultRealm,
            admin_users: adminUsersValue,
            admin_groups: adminGroupsValue,
          },
          extra: {
            title: this.$t("action.sync-user-domain"),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.syncUserDomain = false;
        this.createErrorNotificationForApp(
          err,
          `${this.$t("task.cannot_create_task")} ${this.$t(
            "action.sync-user-domain"
          )}`
        );
      }
    },
    syncUserDomainCompleted(taskContext, taskResult) {
      this.loading.syncUserDomain = false;
      const out = (taskResult && taskResult.output) || {};
      this.saveSuccessMessage = this.$t("settings.realm_sync_saved_message", {
        realm: out.realm || this.selectedDomain,
      });
      this.getConfiguration();
    },
    syncUserDomainAborted(taskResult) {
      this.loading.syncUserDomain = false;
      this.error.syncUserDomain = this.$t("error.generic_error");
      this.createErrorNotificationForApp(
        taskResult,
        this.$t("action.sync-user-domain")
      );
    },
    syncUserDomainValidationFailed(validationErrors) {
      this.loading.syncUserDomain = false;
      for (const validationError of validationErrors) {
        const param = validationError.parameter || validationError.field;
        const msg = this.getI18nStringWithFallback(
          "settings.validation_" + validationError.error,
          "error." + validationError.error,
          this.core
        );
        if (param === "domain") {
          this.error.domain = msg;
        } else if (param === "admin_users") {
          this.error.admin_users = msg;
        } else if (param === "admin_groups") {
          this.error.admin_groups = msg;
        }
        this.error.syncUserDomain = msg;
      }
    },
  },
};
</script>

<style scoped lang="scss">
.root-password-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.root-password-title {
  font-size: 0.875rem;
  font-weight: 600;
}
</style>
