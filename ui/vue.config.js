const { defineConfig } = require("@vue/cli-service");

module.exports = defineConfig({
  publicPath: "./",
  productionSourceMap: false,
  transpileDependencies: false,
  chainWebpack: (config) => {
    config.optimization.minimizer("terser").tap((args) => {
      args[0].terserOptions.keep_classnames = true;
      args[0].terserOptions.keep_fnames = true;
      return args;
    });
  },
});
