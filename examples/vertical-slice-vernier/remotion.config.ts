import { Config } from "@remotion/cli/config";
import path from "path";

Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);
Config.setConcurrency(2);
Config.setChromiumOpenGlRenderer("angle");

const externalNodeModules = process.env.REMOTION_EXTERNAL_NODE_MODULES;
if (externalNodeModules) {
  const resolved = path.resolve(externalNodeModules);
  Config.overrideWebpackConfig((currentConfig) => {
    const existingModules = currentConfig.resolve?.modules ?? ["node_modules"];
    const existingLoaderModules = currentConfig.resolveLoader?.modules ?? ["node_modules"];
    return {
      ...currentConfig,
      resolve: {
        ...currentConfig.resolve,
        modules: [...existingModules, resolved],
      },
      resolveLoader: {
        ...currentConfig.resolveLoader,
        modules: [...existingLoaderModules, resolved],
      },
    };
  });
}
