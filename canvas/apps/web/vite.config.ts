import { mergeConfig, defineConfig } from "vite";
import { workbenchViteConfig } from "../../packages/workbench/vite";

export default defineConfig(mergeConfig(workbenchViteConfig(new URL("./", import.meta.url)), {
    base: "/canvas-ui/",
    build: { outDir: "../../../web/canvas-ui", emptyOutDir: true },
}));
