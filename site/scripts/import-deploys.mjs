// Turns the public logs of the deploys into recordings: what each deploy asked as a visitor would, and whether it got it.
//
//   node scripts/import-deploys.mjs
//
// It needs gh, signed in to any account. Only the nine sentences are taken that deploy.py says after a deploy, and of what came
// only whether it was right, because an answer is written by whoever answers. Anything else stops the import. Every attempt is
// kept, so a claim falls back when a newer deploy finds something wrong, or ends in the middle.
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { LANES, gh, logs } from "./import-runs.mjs";

const SOURCE = "oplf-svg/cloud-labs";
const WORKFLOW = "site.yml";
const FILE = new URL("../packages/core/data/deploys.json", import.meta.url);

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
/** Where a copy wants another answer: Firebase cannot refuse a method, so Google's copy has to ignore what is sent to it. */
export const OWN = { gcp: { "something sent to it": "ignored" } };
/** The job whose answers are about the copy that visitors get, for each cloud. On Google that is the step to the live channel. */
export const VISITED = { aws: "deploy-aws", azure: "deploy-azure", gcp: "release-gcp" };
/** Jobs that put the site where no visitor goes: Google's preview channel, which ends after a day. What they say is not imported. */
export const PREVIEWS = ["deploy-gcp"];
/** What it says when it stops before it has changed anything, up to what differs. After any other end nobody knows what is there. */
export const BEFORE = ["Nobody has looked at this yet.", "Not deployed, because of the night run: ", "Not deployed, because of the rules on GitHub: ", "There is a newer version of the site on main. ", "This is not what was looked at. ", "This is not the repo that the site is deployed from.", "Not set: ", "GitHub's subject is not this repo's ", "Azure refused the sign-in: ", "Terraform could not be installed.",
  // Google's step to the live channel, before it releases anything.
  "Google refused the sign-in: ", "Google refused to let the deploy act as site-deploy: ", "There is no site on Google yet. ", "The preview channel has ended", "Google refused to say what is on the preview channel: ", "The preview channel shows ", "The version on the preview channel holds other files than were looked at: "];
/** A copy that is off is not asked, and shows nothing. */
export const OFF = "The distribution is off until it is on the free plan, so nothing is public yet.";
// Stands for a deploy that was not asked about: none of its addresses was seen right. The site says it in its own words.
export const NONE = "0 addresses with the bytes that were built";
const LINE = /^((?:deploy|release)-[a-z]+)\t[^\t]*\t(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z) (ok  |FAIL) (.+)$/;
// The address that a deploy says it put the site at, before it asks it as a visitor would.
const HOST = /^((?:deploy|release)-[a-z]+)\t[^\t]*\t\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z https:\/\/([a-z0-9.-]+)\/$/;
const entry = (what) => Object.entries(SAID).find(([sentence]) => new RegExp(`^(?:${sentence})$`).test(what));
/** The answer that a sentence wants on a lane. */
export const wantedOn = (lane, sentence) => OWN[lane]?.[sentence] ?? SAID[sentence];
/** The lane of a job's line, or null for a preview's. Any other job stops the import. */
function laneOf(job) {
  if (PREVIEWS.includes(job)) return null;
  const lane = Object.keys(VISITED).find((id) => VISITED[id] === job);
  if (!lane || !LANES.some((known) => known.id === lane)) throw new Error(`unknown lane ${job.replace(/^(?:deploy|release)-/, "")}`);
  return lane;
}

/** Reads what one log says about what visitors get. */
export function parseLog(log) {
  const checks = [];
  for (const line of log.split("\n")) {
    const hit = LINE.exec(line.trimEnd());
    if (!hit) continue;
    const [, job, time, verdict, words] = hit;
    const lane = laneOf(job);
    if (lane === null) continue;
    const ok = verdict === "ok  ";
    const what = words.slice(0, words.indexOf(": "));
    const answer = words.slice(words.indexOf(": ") + 2);
    const known = entry(what);
    const wanted = known && wantedOn(lane, known[0]);
    const right = known && (ok ? answer === wanted : answer.endsWith(`, should be ${wanted}`) && !answer.startsWith(`${wanted}, should be `));
    if (!right) throw new Error("a line of the log is not in the expected form, so nothing was imported");
    checks.push({ lane, time: Date.parse(time), what, got: ok ? "yes" : "error", ok, ...(ok ? {} : { wanted: "yes" }) });
  }
  checks.sort((a, b) => a.time - b.time);
  for (const { id } of LANES) {
    const said = checks.filter((check) => check.lane === id).map((check) => entry(check.what)[0]);
    if (said.length > 0 && said.toSorted().join() !== Object.keys(SAID).toSorted().join()) throw new Error(`the deploy to ${id} did not say each of its sentences once`);
  }
  return checks.map(({ time, ...check }) => ({ at: time - checks[0].time, ...check }));
}

/** Where each deploy says it put the site, for each cloud. Only where it said so; two addresses for one cloud stop the import. */
export function hostsOf(log) {
  const hosts = {};
  for (const line of log.split("\n")) {
    const hit = HOST.exec(line.trimEnd());
    if (!hit) continue;
    const [, job, host] = hit;
    const lane = laneOf(job);
    if (lane === null) continue;
    if (hosts[lane] && hosts[lane] !== host) throw new Error(`the deploy to ${lane} named two addresses`);
    hosts[lane] = host;
  }
  return Object.fromEntries(Object.entries(hosts).toSorted(([a], [b]) => (a < b ? -1 : 1)));
}

/** Looks at how each deploy ended. One that stopped before it changed anything does not count. One that ended in the middle, or that nobody asked about, is wrong. */
export function agree(jobs, checks, log) {
  const all = [...checks];
  const lines = log.split("\n").map((line) => line.trimEnd());
  for (const { id } of LANES) {
    const own = checks.filter((check) => check.lane === id);
    const job = jobs.find(({ name }) => name === VISITED[id]);
    const says = (text) => lines.some((line) => line.startsWith(`${VISITED[id]}\t`) && line.replace(/^\S+\t[^\t]*\t\S+ /, "").startsWith(text));
    const good = own.length > 0 && own.every((check) => check.ok);
    const bad = own.some((check) => !check.ok);
    const stopped = () => BEFORE.some((text) => says(`Stopped. ${text}`));
    // Nobody approved it, or somebody refused to: it never began, and ran no step.
    if (!job || job.conclusion === "skipped" || (job.conclusion !== "success" && job.steps.length === 0)) {
      if (own.length > 0) throw new Error(`the deploy to ${id} never began, and says something`);
    } else if (job.conclusion === "success") {
      if (bad || (!good && !says(OFF))) throw new Error(`the deploy to ${id} ended in another way than its answers say`);
      if (!good) all.push({ at: 0, lane: id, what: NONE, got: "nothing there", ok: true });
    } else if (good) throw new Error(`the deploy to ${id} ended in another way than its answers say`);
    else if (!bad && !stopped()) all.push({ at: 0, lane: id, what: NONE, got: "error", ok: false, wanted: "yes" });
  }
  return all;
}

/** What is on file, and every attempt on main that came since and deployed something, the oldest first. `ask` is gh, or a stand-in for it. */
export function collect(ask = gh, old = []) {
  const list = JSON.parse(ask("run", "list", "--repo", SOURCE, "--workflow", WORKFLOW, "--branch", "main", "--limit", "200", "--json", "databaseId,number,attempt,event,headBranch"));
  const runs = [...old];
  // The clock and a pull request deploy nothing.
  for (const { databaseId, number, attempt: attempts } of list.filter(({ event, headBranch }) => headBranch === "main" && ["push", "workflow_dispatch"].includes(event))) {
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      // One on file from before the addresses were kept is asked again, and replaced.
      const kept = runs.findIndex((run) => run.number === number && run.attempt === attempt);
      if (kept >= 0 && runs[kept].hosts) continue;
      const one = ["run", "view", `${databaseId}`, "--repo", SOURCE, "--attempt", `${attempt}`];
      const info = JSON.parse(ask(...one, "--json", "headSha,startedAt,status,jobs"));
      if (info.status !== "completed") continue;
      // Only the jobs whose answers are about a copy that visitors get: never a preview's.
      const log = logs(ask, SOURCE, info.jobs.filter(({ name }) => Object.values(VISITED).includes(name)));
      const checks = agree(info.jobs, parseLog(log), log);
      const run = { number, attempt, url: `https://github.com/${SOURCE}/actions/runs/${databaseId}/attempts/${attempt}`, commit: info.headSha.slice(0, 7), date: info.startedAt, hosts: hostsOf(log), checks };
      if (kept >= 0) runs[kept] = run;
      else if (checks.length > 0) runs.push(run);
    }
  }
  return { repo: SOURCE, workflow: WORKFLOW, runs: runs.toSorted((a, b) => a.number - b.number || a.attempt - b.attempt) };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const all = collect(gh, JSON.parse(readFileSync(FILE, "utf8")).runs);
  writeFileSync(FILE, JSON.stringify(all, null, 1) + "\n");
  for (const run of all.runs) console.log(`run ${run.number}, attempt ${run.attempt} ${run.commit}: ${run.checks.filter((check) => check.ok).length} of ${run.checks.length} as intended`);
  console.log(`${all.runs.length} deploys`);
}
