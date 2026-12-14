// Runs after `vite build --mode legacy`: makes the output run on Tizen 2.x
// (WebKit 538.1: no ES2015 syntax, no Symbol) and fails if any file is not ES5.
// Both steps are from ksleontiev's patch for a 2016 TV (issue #43).
import * as babel from "@babel/core";
import * as acorn from "acorn";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";

const dir = new URL("../dist-legacy/assets/", import.meta.url);
const scripts = readdirSync(dir).filter((name) => name.endsWith(".js"));
const HELPER = /function _unsupportedIterableToArray\d*\(r, a\) \{/g;
const BRANCH =
  /(function _unsupportedIterableToArray\d*\(r, a\) \{[\s\S]*?)"Map" === t \|\| "Set" === t \? Array\.from\(r\) :([\s\S]*?(_arrayLikeToArray\d*)\(r, a\))/g;

let helpers = 0;
let patched = 0;
for (const name of scripts) {
  const file = new URL(name, dir);
  let code = readFileSync(file, "utf8");
  if (name.startsWith("polyfills-")) {
    code = babel.transformSync(code, {
      babelrc: false,
      configFile: false,
      sourceType: "script",
      compact: false,
      presets: [["@babel/preset-env", { targets: { safari: "7" }, modules: false }]],
    }).code;
  }
  // Without Symbol, Babel's `for...of` helper gives up on a NodeList or
  // StyleSheetList: copy anything with a length by index first.
  helpers += (code.match(HELPER) ?? []).length;
  code = code.replace(BRANCH, (_match, head, tail, copy) => {
    patched += 1;
    return (
      `${head}"Map" === t || "Set" === t ? Array.from(r) : ` +
      `"number" == typeof r.length && "function" != typeof r ? ${copy}(r, a) :${tail}`
    );
  });
  acorn.parse(code, { ecmaVersion: 5 });
  writeFileSync(file, code);
}
if (patched !== helpers) {
  throw new Error(`patched ${patched} of ${helpers} for...of helpers: Babel's output changed`);
}
console.log(`${scripts.length} scripts are ES5, ${patched} for...of helpers patched`);
