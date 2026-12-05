import Vue from "vue";
import App from "./App.vue";
import router from "./router";
import store from "./store";
import CarbonComponentsVue from "@carbon/vue";
import VueI18n from "vue-i18n";
import VueDateFns from "vue-date-fns";
import axios from "axios";
import ns8Lib, { Filters } from "@nethserver/ns8-ui-lib";

import enMessages from "../public/i18n/en/translation.json";
import deMessages from "../public/i18n/de/translation.json";

Vue.config.productionTip = false;
Vue.prototype.axios = axios;

Vue.use(CarbonComponentsVue);
Vue.use(VueDateFns);
Vue.use(ns8Lib);
Vue.use(VueI18n);

Object.entries(Filters).forEach(([filterName, filterFn]) => {
  Vue.filter(filterName, filterFn);
});

const parentLocale =
  window.parent &&
  window.parent.core &&
  window.parent.core.$root &&
  window.parent.core.$root.$i18n &&
  window.parent.core.$root.$i18n.locale
    ? window.parent.core.$root.$i18n.locale
    : navigator.language.substring(0, 2);

const activeLocale = ["en", "de"].includes(parentLocale) ? parentLocale : "en";

const i18n = new VueI18n({
  locale: activeLocale,
  fallbackLocale: "en",
  silentFallbackWarn: true,
  messages: {
    de: deMessages,
    en: enMessages,
  },
});

new Vue({
  router,
  store,
  i18n,
  render: (h) => h(App),
}).$mount("#ns8-app");
