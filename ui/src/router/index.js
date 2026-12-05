import Vue from "vue";
import VueRouter from "vue-router";
import Status from "../views/Status.vue";
import Networking from "../views/Networking.vue";
import StorageZfs from "../views/StorageZfs.vue";
import MultiNode from "../views/MultiNode.vue";
import Settings from "../views/Settings.vue";
import About from "../views/About.vue";

Vue.use(VueRouter);

const routes = [
  {
    path: "/",
    redirect: "/status",
  },
  {
    path: "/status",
    name: "Status",
    component: Status,
  },
  {
    path: "/networking",
    name: "Networking",
    component: Networking,
  },
  {
    path: "/storage-zfs",
    name: "StorageZfs",
    component: StorageZfs,
  },
  {
    path: "/multi-node",
    name: "MultiNode",
    component: MultiNode,
  },
  {
    path: "/settings",
    name: "Settings",
    component: Settings,
  },
  {
    path: "/about",
    name: "About",
    component: About,
  },
];

const router = new VueRouter({
  base: process.env.BASE_URL,
  routes,
});

export default router;
