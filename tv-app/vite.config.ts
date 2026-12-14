import legacy from "@vitejs/plugin-legacy";
import { readFileSync } from "node:fs";
import { defineConfig } from "vitest/config";

// config.xml is the single source of the app version (Home Assistant reads it too).
const appVersion =
  /<widget\b[^>]*\bversion="([^"]+)"/.exec(readFileSync("public/config.xml", "utf8"))?.[1] ??
  "0.0.0";

// Tizen 2.x (WebKit 538.1) has no Symbol, Map, Set or Promise, and core-js's Symbol
// polyfill breaks there, so its polyfills are listed by hand (issue #43).
const OLD_WEBKIT_POLYFILLS = [
  "es.global-this",
  "es.object.assign",
  "es.object.entries",
  "es.object.values",
  "es.array.from",
  "es.array.includes",
  "es.array.find",
  "es.array.find-index",
  "es.array.iterator",
  "es.string.iterator",
  "es.string.includes",
  "es.string.starts-with",
  "es.string.ends-with",
  "es.promise",
  "web.dom-collections.for-each",
  "web.dom-collections.iterator",
  "web.url",
  "web.url-search-params",
];

// `--mode legacy` builds the separate package for Tizen 2.x TVs.
export default defineConfig(({ mode }) => ({
  // Tizen loads files from the package root, so asset paths must be relative.
  base: "./",
  define: {
    __APP_VERSION__: JSON.stringify(appVersion),
  },
  plugins: [
    // Tizen 4.0 (2018) ships Chromium 56: no ES modules, so emit legacy chunks only.
    // Tizen 3.0 (2017) runs Chromium 47, whose V8 allows `class` only in strict mode;
    // Babel thinks Chrome 46+ has classes, so target 45 to have them transpiled.
    legacy(
      mode === "legacy"
        ? {
            targets: ["safari >= 7"],
            renderModernChunks: false,
            polyfills: OLD_WEBKIT_POLYFILLS,
          }
        : { targets: ["chrome >= 45"], renderModernChunks: false },
    ),
  ],
  ...(mode === "legacy"
    ? { css: { transformer: "lightningcss" as const, lightningcss: { targets: { safari: 7 << 16 } } } }
    : {}),
  build: {
    outDir: mode === "legacy" ? "dist-legacy" : "dist",
    assetsInlineLimit: 0,
    // es5.mjs matches Babel's readable output, and the preload helper uses
    // `for...of` on a NodeList.
    ...(mode === "legacy" ? { cssTarget: ["safari7"], minify: false, modulePreload: false as const } : {}),
  },
  test: {
    environment: "happy-dom",
  },
}));
