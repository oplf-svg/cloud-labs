// Keeps a copy of GitHub's answer about the runs of cloud-labs with the site, for /live/ to show before it asks itself, and
// for a visitor without JavaScript. Only what the page's own filter lets through is written.
//
//   node scripts/import-live.mjs
//
// It needs gh. The answers are public; the copy has no account, address or name in it.
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { RUNS_URL, WORKFLOWS_URL, filterRuns, filterWorkflows, isFull } from "../pages/src/live/feed.ts";

const FILE = new URL("../pages/src/live/copy.json", import.meta.url);
const ask = (url) => JSON.parse(execFileSync("gh", ["api", url.replace("https://api.github.com/", "")], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 }));

/** The copy: when it was asked, the runs, whether each workflow is on, and whether the answer was full. */
export function copy(runs, workflows, asked) {
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(asked)) throw new Error("not a time");
  return { asked, runs: filterRuns(runs), states: filterWorkflows(workflows), full: isFull(runs) };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const asked = new Date().toISOString().replace(/\.\d+Z$/, "Z");
  const kept = copy(ask(RUNS_URL), ask(WORKFLOWS_URL), asked);
  writeFileSync(FILE, JSON.stringify(kept, null, 1) + "\n");
  console.log(`${kept.runs.length} runs, asked at ${asked}`);
}
