// Red if a file of browser tests is missing from what has just run, or none of its tests passed: a test that is gone or
// skipped turns nothing red by itself. deploy/built.sh runs it after the browser tests, on the report that they leave.
//
//   node scripts/ran.mjs test-results/ran.json
import { readFileSync, realpathSync } from "node:fs";
import { pathToFileURL } from "node:url";

export const SPECS = ["arena-live", "arena", "copies", "live", "pages", "pictures", "recorder", "seen"].map((name) => `${name}.spec.ts`);

/** The files of SPECS that have no passed test in Playwright's report. */
export function without(report) {
  const passed = new Set();
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) if (spec.tests.some((one) => one.status === "expected")) passed.add(spec.file);
    for (const inner of suite.suites ?? []) walk(inner);
  };
  for (const suite of report.suites ?? []) walk(suite);
  return SPECS.filter((name) => !passed.has(name));
}

if (import.meta.url === pathToFileURL(realpathSync(process.argv[1] ?? ".")).href) {
  const missing = without(JSON.parse(readFileSync(process.argv[2], "utf8")));
  if (missing.length) console.error(`No browser test ran and passed from: ${missing.join(", ")}`);
  process.exitCode = missing.length ? 1 : 0;
}
