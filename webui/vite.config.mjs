import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

function cssOnlyEntryPlugin() {
  return {
    name: "rkllm-css-only-entry",
    generateBundle(_options, bundle) {
      for (const [fileName, chunk] of Object.entries(bundle)) {
        if (
          chunk.type === "chunk" &&
          chunk.isEntry &&
          chunk.facadeModuleId &&
          chunk.facadeModuleId.endsWith(".css")
        ) {
          delete bundle[fileName];
        }
      }
    },
  };
}

export default defineConfig({
  publicDir: false,
  plugins: [cssOnlyEntryPlugin()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsDir: "",
    sourcemap: false,
    rollupOptions: {
      input: {
        style: fileURLToPath(new URL("./styles/main.css", import.meta.url)),
      },
      output: {
        assetFileNames: "style[extname]",
      },
    },
  },
});
