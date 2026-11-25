// Turns the public logs of the deploys into recordings: what each deploy asked as a visitor would, and whether it got it.
//
//   node scripts/import-deploys.mjs
//
// It needs gh, signed in to any account. Only the nine sentences are taken that deploy.py says after a deploy, and of what came
// only whether it was right, because an answer is written by whoever answers. Anything else stops the import. Every attempt is
// kept, so a claim falls back when a newer deploy finds something wrong.
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { LANES, gh } from "./import-runs.mjs";

const SOURCE = "oplf-svg/cloud-labs";
const WORKFLOW = "site.yml";

/** What deploy.py says, and what has to come. */
export const SAID = {
  "\\d{1,4} addresses with the bytes that were built": "all",
  "each with its own type": "all",
  "headers that protect visitors": "all",
  cookies: "none",
  "sign-in pages": "none",
  "an address that does not exist": "404 and its page",
  "a page without its last slash": "moved there",
  "a visit without TLS": "moved to TLS",
  "something sent to it": "refused",
};
const LINE = /^deploy-([a-z]+)\t[^\t]*\t(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z) (ok  |FAIL) (.+)$/;
const entry = (what) => Object.entries(SAID).find(([sentence]) => new RegExp(`^(?:${sentence})$`).test(what));

/** Reads one log. A deploy that stopped before it asked anything says nothing here, and does not count. */
export function parseLog(log) {
  const checks = [];
  for (const line of log.split("\n")) {
    const hit = LINE.exec(line.trimEnd());
    if (!hit) continue;
    const [, lane, time, verdict, words] = hit;
    if (!LANES.some((known) => known.id === lane)) throw new Error(`unknown lane ${lane}`);
    const ok = verdict === "ok  ";
    const what = words.slice(0, words.indexOf(": "));
    const answer = words.slice(words.indexOf(": ") + 2);
    const known = entry(what);
    const right = known && (ok ? answer === known[1] : answer.endsWith(`, should be ${known[1]}`) && !answer.startsWith(`${known[1]}, should be `));
    if (!right) throw new Error("a line of the log is not in the expected form, so nothing was imported");
    checks.push({ lane, time: Date.parse(time), what, got: ok ? "yes" : "error", ok });
  }
  checks.sort((a, b) => a.time - b.time);
  for (const { id } of LANES) {
    const said = checks.filter((check) => check.lane === id).map((check) => entry(check.what)[0]);
    if (said.length > 0 && said.toSorted().join() !== Object.keys(SAID).toSorted().join()) throw new Error(`the deploy to ${id} did not say each of its sentences once`);
  }
  return checks.map(({ time, ...check }) => ({ at: time - checks[0].time, ...check }));
}

/** Stops if a job ended in another way than its answers say. */
export function agree(jobs, checks) {
  for (const { id } of LANES) {
    const own = checks.filter((check) => check.lane === id);
    const ended = jobs.find((job) => job.name === `deploy-${id}`)?.conclusion;
    if (own.length > 0 && ended !== (own.every((check) => check.ok) ? "success" : "failure")) throw new Error(`the deploy to ${id} ended in another way than its answers say`);
  }
}

/** All attempts of all runs on main that deployed something, the oldest first. `ask` is gh, or a stand-in for it. */
export function collect(ask = gh) {
  const list = JSON.parse(ask("run", "list", "--repo", SOURCE, "--workflow", WORKFLOW, "--branch", "main", "--limit", "50", "--json", "databaseId,number,attempt,event"));
  const runs = [];
  // The clock and a pull request deploy nothing.
  for (const { databaseId, number, attempt: attempts } of list.filter(({ event }) => ["push", "workflow_dispatch"].includes(event)).toSorted((a, b) => a.number - b.number)) {
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      const one = ["run", "view", `${databaseId}`, "--repo", SOURCE, "--attempt", `${attempt}`];
      const info = JSON.parse(ask(...one, "--json", "headSha,startedAt,status,jobs"));
      if (info.status !== "completed" || !info.jobs.some(({ name, conclusion }) => name.startsWith("deploy-") && ["success", "failure"].includes(conclusion))) continue;
      const checks = parseLog(ask(...one, "--log"));
      agree(info.jobs, checks);
      if (checks.length > 0) runs.push({ number, attempt, url: `https://github.com/${SOURCE}/actions/runs/${databaseId}/attempts/${attempt}`, commit: info.headSha.slice(0, 7), date: info.startedAt, checks });
    }
  }
  return { repo: SOURCE, workflow: WORKFLOW, runs };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const all = collect();
  writeFileSync(new URL("../packages/core/data/deploys.json", import.meta.url), JSON.stringify(all, null, 1) + "\n");
  for (const run of all.runs) console.log(`run ${run.number}, attempt ${run.attempt} ${run.commit}: ${run.checks.filter((check) => check.ok).length} of ${run.checks.length} as intended`);
  console.log(`${all.runs.length} deploys`);
}
