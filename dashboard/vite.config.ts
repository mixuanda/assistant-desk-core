import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const bundled = [
  "react",
  "react-dom",
  "scheduler",
  "lucide-react",
  "@fontsource-variable/inter",
];
export default defineConfig({
  plugins: [
    react(),
    {
      name: "third-party-notices",
      generateBundle() {
        const notices = bundled
          .map(
            (name) =>
              name +
              "\n\n" +
              readFileSync("node_modules/" + name + "/LICENSE", "utf8"),
          )
          .join("\n\n");
        this.emitFile({
          type: "asset",
          fileName: "assets/third-party-licenses.txt",
          source: notices,
        });
      },
    },
  ],
  build: {
    outDir: "../adc/static",
    emptyOutDir: true,
    sourcemap: false,
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: "react",
              test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/,
            },
          ],
        },
      },
    },
  },
});
