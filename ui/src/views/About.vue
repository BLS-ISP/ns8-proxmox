<template>
  <div class="bx--grid bx--grid--full-width">
    <div class="bx--row">
      <div class="bx--col-lg-16 page-toolbar">
        <h2>{{ $t("about.title") }}</h2>
      </div>
    </div>

    <div class="bx--row">
      <div class="bx--col-lg-12">
        <cv-tile light class="section-tile">
          <cv-skeleton-text
            v-if="loading.version"
            :paragraph="true"
            :line-count="6"
          />

          <div v-else-if="error.version">
            <NsInlineNotification
              kind="error"
              :title="$t('error.cannot_retrieve_module_info')"
              :description="error.version"
              :showCloseButton="false"
            />
          </div>

          <div v-else>
            <div class="about-brand-row mg-bottom-md">
              <img
                class="module-logo"
                :src="require('@/assets/module_default_logo.svg')"
                :alt="app && app.name ? app.name : 'Proxmox VE'"
              />
              <div>
                <h3>{{ app && app.name ? app.name : "Proxmox VE" }}</h3>
                <p class="about-subtitle">
                  {{ getApplicationDescription() }}
                </p>
              </div>
            </div>

            <div class="kv-list mg-bottom-lg">
              <div class="kv-row">
                <span class="kv-label">{{ $t("about.upstream_version") }}</span>
                <span class="kv-value">
                  {{
                    (app && app.upstream_name) ||
                    "Proxmox VE 9 (Debian 13 Trixie)"
                  }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("about.container_source") }}</span>
                <span class="kv-value mono">
                  {{ (app && app.source) || "ghcr.io/bls-isp/proxmox" }}
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-label">{{ $t("about.license") }}</span>
                <span class="kv-value">GPL-3.0-or-later</span>
              </div>
              <div
                v-if="app && app.authors && app.authors.length"
                class="kv-row"
              >
                <span class="kv-label">{{ $t("about.authors") }}</span>
                <span class="kv-value">
                  <span v-for="(author, idx) in app.authors" :key="idx">
                    {{ author.name }}
                    <a v-if="author.email" :href="'mailto:' + author.email">
                      &lt;{{ author.email }}&gt;
                    </a>
                  </span>
                </span>
              </div>
              <div
                v-if="app && app.docs && app.docs.documentation_url"
                class="kv-row"
              >
                <span class="kv-label">{{ $t("about.documentation") }}</span>
                <span class="kv-value">
                  <cv-link
                    :href="app.docs.documentation_url"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ app.docs.documentation_url }}
                  </cv-link>
                </span>
              </div>
              <div v-if="app && app.docs && app.docs.bug_url" class="kv-row">
                <span class="kv-label">{{ $t("about.bug_tracker") }}</span>
                <span class="kv-value">
                  <cv-link
                    :href="app.docs.bug_url"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ app.docs.bug_url }}
                  </cv-link>
                </span>
              </div>
              <div v-if="app && app.docs && app.docs.code_url" class="kv-row">
                <span class="kv-label">{{ $t("about.source_code") }}</span>
                <span class="kv-value">
                  <cv-link
                    :href="app.docs.code_url"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ app.docs.code_url }}
                  </cv-link>
                </span>
              </div>
            </div>

            <NsInlineNotification
              kind="info"
              :title="$t('about.architecture_summary_title')"
              :description="$t('about.architecture_summary_description')"
              :showCloseButton="false"
            />
          </div>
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
  UtilService,
  IconService,
} from "@nethserver/ns8-ui-lib";

export default {
  name: "About",
  components: {},
  mixins: [UtilService, IconService, QueryParamService, PageTitleService],
  pageTitle() {
    return this.$t("about.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "about",
      },
      appName: "Proxmox VE",
      urlCheckInterval: null,
      app: null,
      loading: {
        version: true,
      },
      error: {
        version: "",
      },
    };
  },
  computed: {
    ...mapState(["core"]),
  },
  created() {
    this.loadMetadata();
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
    async loadMetadata() {
      this.loading.version = true;
      this.error.version = "";
      try {
        const res = await this.axios.get("./metadata.json");
        this.app = res.data;
        if (this.app && this.app.name) {
          this.appName = this.app.name;
        }
      } catch (err) {
        console.error("Error loading metadata.json", err);
        this.error.version = this.getErrorMessage(err);
      } finally {
        this.loading.version = false;
      }
    },
    getApplicationDescription() {
      if (!this.app || !this.app.description) {
        return "";
      }
      if (this.core) {
        return this.getAppDescription(this.app, this.core);
      }
      const lang = (this.$i18n && this.$i18n.locale) || "en";
      return this.app.description[lang] || this.app.description.en || "";
    },
  },
};
</script>

<style scoped lang="scss">
.about-brand-row {
  display: flex;
  align-items: center;
  gap: 1.25rem;
}

.module-logo {
  width: 4rem;
  height: 4rem;
  flex-shrink: 0;
}

.about-subtitle {
  margin-top: 0.35rem;
  color: #525252;
  line-height: 1.45;
}
</style>
