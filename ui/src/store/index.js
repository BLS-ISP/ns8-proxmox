import Vue from "vue";
import Vuex from "vuex";

Vue.use(Vuex);

export default new Vuex.Store({
  state: {
    instanceName: "",
    instanceLabel: "",
    core: null,
    isAppSideMenuShown: false,
    firstLoadComplete: false,
  },
  getters: {},
  mutations: {
    setInstanceName(state, instanceName) {
      state.instanceName = instanceName;
    },
    setInstanceLabel(state, instanceLabel) {
      state.instanceLabel = instanceLabel;
    },
    setCore(state, core) {
      state.core = core;
    },
    setAppSideMenuShown(state, value) {
      state.isAppSideMenuShown = value;
    },
    setFirstLoadComplete(state, value) {
      state.firstLoadComplete = value;
    },
  },
  actions: {
    setInstanceNameInStore({ commit }, instanceName) {
      commit("setInstanceName", instanceName);
    },
    setInstanceLabelInStore({ commit }, instanceLabel) {
      commit("setInstanceLabel", instanceLabel);
    },
    setCoreInStore({ commit }, core) {
      commit("setCore", core);
    },
    setAppSideMenuShownInStore({ commit }, value) {
      commit("setAppSideMenuShown", value);
    },
    setFirstLoadCompleteInStore({ commit }, value) {
      commit("setFirstLoadComplete", value);
    },
  },
  modules: {},
});
