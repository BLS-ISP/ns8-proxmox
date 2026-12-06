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

            <div class="traefik-instance-block mg-bottom-md">
              <NsComboBox
                v-model="selectedTraefikInstance"
                :title="$t('settings.traefik_instance_label')"
                :label="$t('settings.traefik_instance_placeholder')"
                :invalid-message="error.traefik_instance"
                :auto-filter="false"
                :auto-highlight="true"
                :options="traefikInstanceOptions"
                :disabled="loading.configureModule"
              />
              <div class="bx--form__helper-text traefik-helper-note">
                {{ $t("settings.traefik_instance_helper") }}
              </div>
            </div>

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

    <!-- Section 2: NS8 User Domain (Samba AD / OpenLDAP) Live Directory Search & ACL Sync -->
    <div class="bx--row">
      <div class="bx--col-lg-12">
        <cv-tile light class="section-tile">
          <div class="section-header domain-section-header">
            <div class="domain-title-group">
              <Events20 />
              <h4>{{ $t("settings.user_domain_title") }}</h4>
            </div>
            <NsButton
              v-if="selectedDomain"
              kind="ghost"
              size="small"
              :icon="Renew20"
              :loading="isLoadingDirectory"
              :disabled="isLoadingDirectory || loading.syncUserDomain"
              type="button"
              @click="reloadDirectory"
            >
              {{ $t("settings.reload_directory") }}
            </NsButton>
          </div>
          <p class="section-description">
            {{ $t("settings.user_domain_description") }}
          </p>

          <!-- Post-sync inline summary notification -->
          <NsInlineNotification
            v-if="syncSummary"
            kind="success"
            :title="syncSummary.title"
            :description="syncSummary.description"
            :showCloseButton="true"
            @close="syncSummary = null"
            class="mg-bottom-md"
          />

          <cv-skeleton-text
            v-if="loading.getConfiguration || loading.listUserDomains"
            :paragraph="true"
            :line-count="5"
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

            <NsInlineNotification
              v-if="isAdSyncEnabled"
              kind="info"
              :title="$t('settings.pve_login_tip_title')"
              :description="
                $t('settings.pve_login_tip_description', {
                  realm: selectedDomain || 'ad.example.org',
                })
              "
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
              <NsComboBox
                v-model="selectedPveRole"
                :title="$t('settings.pve_role_label')"
                :label="$t('settings.pve_role_placeholder')"
                :invalid-message="error.pve_role"
                :auto-filter="false"
                :auto-highlight="true"
                :options="pveRoleOptions"
                :disabled="loading.syncUserDomain"
              />

              <DomainPrincipalPicker
                v-model="selectedAdminUsers"
                principalType="user"
                tagKind="blue"
                :items="filteredDirectoryUsers"
                :totalCount="allDirectoryUsers.length"
                :loading="loading.listDomainUsers"
                :disabled="loading.syncUserDomain || !selectedDomain"
                :title="$t('settings.admin_users_label')"
                :placeholder="$t('settings.user_search_placeholder')"
                :helperText="$t('settings.admin_users_helper')"
                :invalidMessage="error.admin_users"
                :emptySelectionLabel="$t('settings.no_users_selected')"
                :noResultsLabel="$t('settings.no_matching_users')"
                :loadingLabel="$t('settings.loading_directory')"
                :countTemplate="$t('settings.users_count_summary')"
                :addCustomTemplate="$t('settings.add_custom_user')"
                :lockedLabel="$t('settings.account_locked')"
                :browseListLabel="$t('settings.browse_directory')"
                :hideListLabel="$t('settings.hide_directory')"
                :removeAriaLabel="$t('settings.remove_principal')"
                :clearSearchLabel="$t('settings.clear_search')"
                @search="onUserSearch"
              />

              <DomainPrincipalPicker
                v-model="selectedAdminGroups"
                principalType="group"
                tagKind="teal"
                :items="filteredDirectoryGroups"
                :totalCount="allDirectoryGroups.length"
                :loading="loading.listDomainGroups"
                :disabled="loading.syncUserDomain || !selectedDomain"
                :title="$t('settings.admin_groups_label')"
                :placeholder="$t('settings.group_search_placeholder')"
                :helperText="$t('settings.admin_groups_helper')"
                :invalidMessage="error.admin_groups"
                :emptySelectionLabel="$t('settings.no_groups_selected')"
                :noResultsLabel="$t('settings.no_matching_groups')"
                :loadingLabel="$t('settings.loading_directory')"
                :countTemplate="$t('settings.groups_count_summary')"
                :memberCountTemplate="$t('settings.group_members_count')"
                :addCustomTemplate="$t('settings.add_custom_group')"
                :browseListLabel="$t('settings.browse_directory')"
                :hideListLabel="$t('settings.hide_directory')"
                :removeAriaLabel="$t('settings.remove_principal')"
                :clearSearchLabel="$t('settings.clear_search')"
                @search="onGroupSearch"
              />
            </template>

            <NsInlineNotification
              v-if="error.listDomainPrincipals"
              kind="warning"
              :title="$t('action.list-domain-principals')"
              :description="error.listDomainPrincipals"
              :showCloseButton="true"
              @close="error.listDomainPrincipals = ''"
              class="mg-bottom-md"
            />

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
import DomainPrincipalPicker from "@/components/DomainPrincipalPicker.vue";
import Save20 from "@carbon/icons-vue/es/save/20";
import Connect20 from "@carbon/icons-vue/es/connect/20";
import Renew20 from "@carbon/icons-vue/es/renew/20";
import Globe20 from "@carbon/icons-vue/es/globe/20";
import Events20 from "@carbon/icons-vue/es/events/20";

const DEFAULT_ADMIN_GROUPS = ["Domain Admins", "admins", "administrators"];

export default {
  name: "Settings",
  components: {
    Globe20,
    Events20,
    DomainPrincipalPicker,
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
      Renew20,
      fqdn: "",
      selectedTraefikInstance: "",
      availableTraefikInstances: [],
      isLetsEncryptEnabled: false,
      isHttpToHttpsEnabled: true,
      isEmergencyPortEnabled: false,
      rootPassword: "",
      isRootPasswordConfigured: false,
      isAdSyncEnabled: false,
      selectedDomain: "",
      isDefaultRealm: true,
      selectedPveRole: "Administrator",
      selectedAdminUsers: [],
      selectedAdminGroups: [...DEFAULT_ADMIN_GROUPS],
      allDirectoryUsers: [],
      allDirectoryGroups: [],
      directoryCache: {},
      userSearchFilter: "",
      groupSearchFilter: "",
      fallbackTriggeredForDomain: "",
      userDomainOptions: [],
      saveSuccessMessage: "",
      syncSummary: null,
      loading: {
        getConfiguration: false,
        configureModule: false,
        listUserDomains: false,
        listDomainUsers: false,
        listDomainGroups: false,
        syncUserDomain: false,
      },
      error: {
        fqdn: "",
        traefik_instance: "",
        root_password: "",
        domain: "",
        pve_role: "",
        admin_users: "",
        admin_groups: "",
        configureModule: "",
        listDomainPrincipals: "",
        syncUserDomain: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core"]),
    isLoadingDirectory() {
      return this.loading.listDomainUsers || this.loading.listDomainGroups;
    },
    traefikInstanceOptions() {
      const baseOption = {
        name: "local-default",
        label: this.$t("settings.traefik_instance_auto_local"),
        value: "",
      };
      const dynamicOptions = (this.availableTraefikInstances || [])
        .filter((item) => item && item.instance)
        .map((item) => ({
          name: item.instance,
          label: item.is_local
            ? this.$t("settings.traefik_instance_local_option", {
                instance: item.instance,
                node: item.node_id,
              })
            : this.$t("settings.traefik_instance_remote_wg_option", {
                instance: item.instance,
                node: item.node_id,
              }),
          value: item.instance,
        }));
      return [baseOption, ...dynamicOptions];
    },
    filteredDirectoryUsers() {
      const q = (this.userSearchFilter || "").trim().toLowerCase();
      if (!q) {
        return this.allDirectoryUsers;
      }
      return this.allDirectoryUsers.filter((u) => {
        const username = String(u.user || "").toLowerCase();
        const displayName = String(u.display_name || "").toLowerCase();
        const mail = String(u.mail || "").toLowerCase();
        return (
          username.includes(q) || displayName.includes(q) || mail.includes(q)
        );
      });
    },
    filteredDirectoryGroups() {
      const q = (this.groupSearchFilter || "").trim().toLowerCase();
      if (!q) {
        return this.allDirectoryGroups;
      }
      return this.allDirectoryGroups.filter((g) => {
        const groupName = String(g.group || "").toLowerCase();
        const description = String(g.description || "").toLowerCase();
        return groupName.includes(q) || description.includes(q);
      });
    },
    pveRoleOptions() {
      return [
        {
          name: "Administrator",
          label: this.$t("settings.role_administrator"),
          value: "Administrator",
        },
        {
          name: "PVEAdmin",
          label: this.$t("settings.role_pve_admin"),
          value: "PVEAdmin",
        },
        {
          name: "PVEVMAdmin",
          label: this.$t("settings.role_pve_vm_admin"),
          value: "PVEVMAdmin",
        },
        {
          name: "PVEVMUser",
          label: this.$t("settings.role_pve_vm_user"),
          value: "PVEVMUser",
        },
        {
          name: "PVEAuditor",
          label: this.$t("settings.role_pve_auditor"),
          value: "PVEAuditor",
        },
      ];
    },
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
    selectedDomain(newDomain, oldDomain) {
      if (newDomain && newDomain !== oldDomain && this.core) {
        this.userSearchFilter = "";
        this.groupSearchFilter = "";
        this.loadDomainDirectory(newDomain, false);
      }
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
    parsePrincipalList(listVal, csvVal, fallbackList = []) {
      if (Array.isArray(listVal)) {
        return listVal.map((s) => String(s).trim()).filter(Boolean);
      }
      if (typeof csvVal === "string" && csvVal.trim() !== "") {
        return csvVal
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
      }
      return [...fallbackList];
    },
    normalizeDirectoryUsers(rawUsers) {
      if (!Array.isArray(rawUsers)) {
        return [];
      }
      return rawUsers
        .filter((u) => u && u.user)
        .map((u) => ({
          user: String(u.user),
          display_name: String(u.display_name || ""),
          mail: String(u.mail || ""),
          locked: Boolean(u.locked),
        }));
    },
    normalizeDirectoryGroups(rawGroups) {
      if (!Array.isArray(rawGroups)) {
        return [];
      }
      return rawGroups
        .filter((g) => g && g.group)
        .map((g) => ({
          group: String(g.group),
          description: String(g.description || ""),
          member_count:
            typeof g.member_count === "number"
              ? g.member_count
              : Array.isArray(g.users)
              ? g.users.length
              : undefined,
        }));
    },
    ensureCacheEntry(domain) {
      if (!this.directoryCache[domain]) {
        this.$set(this.directoryCache, domain, {
          users: [],
          groups: [],
          usersLoaded: false,
          groupsLoaded: false,
        });
      }
      return this.directoryCache[domain];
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
      const cfg = taskResult.output || {};
      this.fqdn = cfg.fqdn || "";
      this.selectedTraefikInstance =
        typeof cfg.traefik_instance === "string" ? cfg.traefik_instance : "";
      this.availableTraefikInstances = Array.isArray(
        cfg.available_traefik_instances
      )
        ? cfg.available_traefik_instances
        : [];
      this.isLetsEncryptEnabled = Boolean(cfg.lets_encrypt);
      this.isHttpToHttpsEnabled =
        typeof cfg.http2https === "boolean" ? cfg.http2https : true;
      this.isEmergencyPortEnabled = Boolean(cfg.emergency_port_enabled);
      this.isRootPasswordConfigured = Boolean(cfg.root_password_configured);
      this.isAdSyncEnabled = Boolean(cfg.ad_sync_enabled);
      this.isDefaultRealm = cfg.default_realm !== false;
      if (cfg.user_domain) {
        this.selectedDomain = cfg.user_domain;
      }
      if (cfg.pve_role) {
        this.selectedPveRole = cfg.pve_role;
      }
      this.selectedAdminUsers = this.parsePrincipalList(
        cfg.admin_users_list,
        cfg.admin_users,
        []
      );
      const parsedGroups = this.parsePrincipalList(
        cfg.admin_groups_list,
        cfg.admin_groups,
        DEFAULT_ADMIN_GROUPS
      );
      this.selectedAdminGroups =
        parsedGroups.length > 0 ? parsedGroups : [...DEFAULT_ADMIN_GROUPS];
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
    reloadDirectory() {
      if (this.selectedDomain) {
        this.$delete(this.directoryCache, this.selectedDomain);
        this.loadDomainDirectory(this.selectedDomain, true);
      }
    },
    onUserSearch(query) {
      // Instant 0ms client-side search over cached domain users
      this.userSearchFilter = typeof query === "string" ? query : "";
    },
    onGroupSearch(query) {
      // Instant 0ms client-side search over cached domain groups
      this.groupSearchFilter = typeof query === "string" ? query : "";
    },
    loadDomainDirectory(domain, forceReload = false) {
      if (!this.core || !domain) {
        return;
      }
      this.error.listDomainPrincipals = "";
      this.fallbackTriggeredForDomain = "";

      const cached = this.directoryCache[domain];
      if (!forceReload && cached && cached.usersLoaded && cached.groupsLoaded) {
        this.allDirectoryUsers = cached.users;
        this.allDirectoryGroups = cached.groups;
        return;
      }

      this.listClusterDomainUsers(domain);
      this.listClusterDomainGroups(domain);
    },
    async listClusterDomainUsers(domain) {
      this.loading.listDomainUsers = true;
      const eventId = this.getUuid();

      this.core.$root.$once(
        `list-domain-users-completed-${eventId}`,
        (taskContext, taskResult) => {
          const rawUsers =
            (taskResult && taskResult.output && taskResult.output.users) || [];
          const normalized = this.normalizeDirectoryUsers(rawUsers);
          const entry = this.ensureCacheEntry(domain);
          entry.users = normalized;
          entry.usersLoaded = true;
          if (this.selectedDomain === domain) {
            this.allDirectoryUsers = normalized;
          }
          this.loading.listDomainUsers = false;
        }
      );
      this.core.$root.$once(`list-domain-users-aborted-${eventId}`, () => {
        this.loading.listDomainUsers = false;
        this.triggerFallbackPrincipalsOnce(domain);
      });

      const res = await to(
        this.createClusterTaskForApp({
          action: "list-domain-users",
          data: {
            domain,
          },
          extra: {
            title: this.$t("action.list-domain-users"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.listDomainUsers = false;
        this.triggerFallbackPrincipalsOnce(domain);
      }
    },
    async listClusterDomainGroups(domain) {
      this.loading.listDomainGroups = true;
      const eventId = this.getUuid();

      this.core.$root.$once(
        `list-domain-groups-completed-${eventId}`,
        (taskContext, taskResult) => {
          const rawGroups =
            (taskResult && taskResult.output && taskResult.output.groups) || [];
          const normalized = this.normalizeDirectoryGroups(rawGroups);
          const entry = this.ensureCacheEntry(domain);
          entry.groups = normalized;
          entry.groupsLoaded = true;
          if (this.selectedDomain === domain) {
            this.allDirectoryGroups = normalized;
          }
          this.loading.listDomainGroups = false;
        }
      );
      this.core.$root.$once(`list-domain-groups-aborted-${eventId}`, () => {
        this.loading.listDomainGroups = false;
        this.triggerFallbackPrincipalsOnce(domain);
      });

      const res = await to(
        this.createClusterTaskForApp({
          action: "list-domain-groups",
          data: {
            domain,
          },
          extra: {
            title: this.$t("action.list-domain-groups"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.listDomainGroups = false;
        this.triggerFallbackPrincipalsOnce(domain);
      }
    },
    triggerFallbackPrincipalsOnce(domain) {
      if (this.fallbackTriggeredForDomain === domain) {
        return;
      }
      this.fallbackTriggeredForDomain = domain;
      this.fallbackListDomainPrincipals(domain);
    },
    async fallbackListDomainPrincipals(domain) {
      if (!this.core || !this.instanceName || !domain) {
        return;
      }
      this.loading.listDomainUsers = true;
      this.loading.listDomainGroups = true;

      const domainVal = domain;
      const searchVal = "";
      const limitVal = 500;
      const eventId = this.getUuid();

      this.core.$root.$once(
        `list-domain-principals-completed-${eventId}`,
        (taskContext, taskResult) => {
          const out = (taskResult && taskResult.output) || {};
          const normalizedUsers = this.normalizeDirectoryUsers(out.users);
          const normalizedGroups = this.normalizeDirectoryGroups(out.groups);
          const entry = this.ensureCacheEntry(domainVal);
          entry.users = normalizedUsers;
          entry.groups = normalizedGroups;
          entry.usersLoaded = true;
          entry.groupsLoaded = true;
          if (this.selectedDomain === domainVal) {
            this.allDirectoryUsers = normalizedUsers;
            this.allDirectoryGroups = normalizedGroups;
          }
          this.loading.listDomainUsers = false;
          this.loading.listDomainGroups = false;
        }
      );
      this.core.$root.$once(
        `list-domain-principals-aborted-${eventId}`,
        (taskResult) => {
          this.loading.listDomainUsers = false;
          this.loading.listDomainGroups = false;
          this.error.listDomainPrincipals = this.$t(
            "settings.cannot_load_domain_principals"
          );
          this.createErrorNotificationForApp(
            taskResult,
            this.$t("settings.cannot_load_domain_principals")
          );
        }
      );
      this.core.$root.$once(
        `list-domain-principals-validation-failed-${eventId}`,
        (validationErrors) => {
          this.loading.listDomainUsers = false;
          this.loading.listDomainGroups = false;
          for (const validationError of validationErrors) {
            this.error.listDomainPrincipals = this.getI18nStringWithFallback(
              "settings.validation_" + validationError.error,
              "error." + validationError.error,
              this.core
            );
          }
        }
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "list-domain-principals",
          data: {
            domain: domainVal,
            search: searchVal,
            limit: limitVal,
          },
          extra: {
            title: this.$t("action.list-domain-principals"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];
      if (err) {
        this.loading.listDomainUsers = false;
        this.loading.listDomainGroups = false;
        this.error.listDomainPrincipals = this.$t(
          "settings.cannot_load_domain_principals"
        );
      }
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
      const traefikInstanceValue = this.selectedTraefikInstance || "";
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "configure-module",
          data: {
            fqdn: fqdnValue,
            lets_encrypt: this.isLetsEncryptEnabled,
            http2https: this.isHttpToHttpsEnabled,
            emergency_port_enabled: this.isEmergencyPortEnabled,
            root_password: rootPasswordValue,
            traefik_instance: traefikInstanceValue,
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
        } else if (param === "traefik_instance") {
          this.error.traefik_instance = i18nError;
        } else if (param === "root_password") {
          this.error.root_password = i18nError;
        } else {
          this.error.configureModule = i18nError;
        }
      }
    },
    async syncUserDomain() {
      this.saveSuccessMessage = "";
      this.syncSummary = null;
      this.error.domain = "";
      this.error.pve_role = "";
      this.error.admin_users = "";
      this.error.admin_groups = "";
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
      const adminUsersList = [...this.selectedAdminUsers];
      const adminGroupsList = [...this.selectedAdminGroups];
      const pveRoleValue = this.selectedPveRole || "Administrator";

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "sync-user-domain",
          data: {
            domain: domainValue,
            enable: this.isAdSyncEnabled,
            default_realm: this.isDefaultRealm,
            admin_users: adminUsersList,
            admin_groups: adminGroupsList,
            pve_role: pveRoleValue,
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
      const realmName = out.realm || this.selectedDomain;
      const roleName = out.pve_role || this.selectedPveRole || "Administrator";
      const syncedAdmins = Array.isArray(out.synced_admins)
        ? out.synced_admins
        : [];
      const syncedGroups = Array.isArray(out.synced_groups)
        ? out.synced_groups
        : [];

      if (this.isAdSyncEnabled) {
        this.syncSummary = {
          title: this.$t("settings.sync_summary_title", {
            realm: realmName,
            role: roleName,
          }),
          description: this.$t("settings.sync_summary_description", {
            userCount: syncedAdmins.length,
            users: syncedAdmins.length ? syncedAdmins.join(", ") : "-",
            groupCount: syncedGroups.length,
            groups: syncedGroups.length ? syncedGroups.join(", ") : "-",
          }),
        };
      } else {
        this.saveSuccessMessage = this.$t("settings.realm_disabled_message", {
          realm: realmName,
        });
      }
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
        } else if (param === "pve_role") {
          this.error.pve_role = msg;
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

.domain-section-header {
  justify-content: space-between;
  flex-wrap: wrap;
}

.domain-title-group {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.traefik-helper-note {
  margin-top: -0.5rem;
}
</style>
