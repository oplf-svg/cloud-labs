// Turns the public logs of the sign-in test into recordings.
//
//   node scripts/import-runs.mjs
//
// It needs gh, signed in to any account: the logs are public, but GitHub wants a sign-in to download them. Only the test's
// own words are taken. A line that looks like anything else stops the import, so nothing else can reach the site. Every
// attempt of a run is kept, because a failed run stays on record.
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const SOURCE = "oplf-svg/cloud-labs";
const WORKFLOW = "sign-in.yml";
export const LANES = JSON.parse(readFileSync(new URL("../packages/core/data/clouds.json", import.meta.url), "utf8")).clouds.map(({ id, name }) => ({ id, name }));

// Every sentence that the test can say. A log is written by a machine that others may try to steer, so nothing else is
// let through, however harmless it looks. A new check needs a new line here, and a person to add it.
const REPO = "(?:webhook-platform|k8s-platform-lab|ai-ops-agent|event-pipeline-lab|cloud-labs)";
const SENTENCES = [
  `sign in as (?:id-)?gha-${REPO}-plan`,
  `sign in as the plan of ${REPO}`,
  "sign in to the state storage",
  `become gha-${REPO}-(?:plan|apply|destroy)`,
  "become a service account",
  "be that role, in the expected account",
  "be in the expected project",
  "use London",
  "create (?:a network|something)",
  "prepare a deployment",
  "change who has access",
  "read the project(?: of the bootstrap)?",
  `read (?:its own resource group|the resource group of (?:${REPO}|the bootstrap))`,
  `(?:read|list) (?:its own state|the state of (?:${REPO}|the bootstrap))`,
  "write its own state",
];
export const WHAT = new RegExp(`^(?:${SENTENCES.join("|")})$`);
const GOT = new Set(["allowed", "denied", "yes", "nothing there"]);
// What the test prints when it got any other answer: a code, a status, or that there was none. It is never shown, because a
// cloud wrote it. The site says "an error".
const OTHER = /^(?:[A-Za-z][A-Za-z0-9._]{1,63}|HTTP [1-5][0-9]{2}|no answer|no error code)$/;
const LINE = /^(\S+)\t[^\t]*\t(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z) (ok  |FAIL) (.+)$/;

/** Reads one log. Returns the checks in the order of their time, with milliseconds since the first. */
export function parseLog(log) {
  const checks = [];
  for (const line of log.split("\n")) {
    const hit = LINE.exec(line.trimEnd());
    if (!hit) continue;
    const [, lane, time, verdict, words] = hit;
    // The first line of each job repeats the token's subject, which holds GitHub's ids.
    if (words.startsWith("GitHub's subject is ")) continue;
    if (!LANES.some((known) => known.id === lane)) throw new Error(`unknown lane ${lane}`);
    const at = words.lastIndexOf(": ");
    const what = words.slice(0, at);
    const [got, wanted, more] = words.slice(at + 2).split(", should be ");
    const ok = verdict === "ok  ";
    const known = GOT.has(got);
    if (!WHAT.test(what) || more !== undefined || ok !== (wanted === undefined) || (ok ? !known : !GOT.has(wanted)) || (!known && !OTHER.test(got))) {
      throw new Error("a line of the log is not in the expected form, so nothing was imported");
    }
    checks.push({ lane, time: Date.parse(time), what, got: known ? got : "error", ok, ...(ok ? {} : { wanted }) });
  }
  if (checks.length === 0) throw new Error("no checks found");
  checks.sort((a, b) => a.time - b.time);
  const start = checks[0].time;
  return checks.map(({ time, ...check }) => ({ at: time - start, ...check }));
}

/** Stops if a job ended in another way than its answers say. One that broke off before it said anything must not look like a good one. */
export function agree(jobs, checks) {
  for (const { id } of LANES) {
    const job = jobs.find((one) => one.name === id);
    const own = checks.filter((check) => check.lane === id);
    const good = own.length > 0 && own.every((check) => check.ok);
    const ended = job ? job.conclusion === "success" : own.length === 0;
    if (job ? good !== ended || (!ended && own.length === 0) : !ended) throw new Error(`the job of ${id} ended in another way than its answers say`);
  }
}

/** One attempt. `info.attempts` is how many the run had: a run that was never repeated needs no number. */
export function toRun(info, log) {
  const checks = parseLog(log);
  const repeated = info.attempts > 1;
  const url = repeated ? `${info.url}/attempts/${info.attempt}` : info.url;
  return {
    number: info.number,
    ...(repeated ? { attempt: info.attempt } : {}),
    url,
    commit: info.headSha.slice(0, 7),
    date: info.startedAt,
    checks,
    lanes: LANES.filter((lane) => checks.some((check) => check.lane === lane.id)).map((lane) => ({
      ...lane,
      url: info.jobs.find((job) => job.name === lane.id)?.url ?? url,
    })),
  };
}

export const gh = (...args) => execFileSync("gh", args, { encoding: "utf8", maxBuffer: 1 << 26 });

/** All attempts of all runs, the oldest first. `ask` is gh, or a stand-in for it. */
export function collect(ask = gh) {
  const list = JSON.parse(ask("run", "list", "--repo", SOURCE, "--workflow", WORKFLOW, "--limit", "50", "--json", "databaseId,number,attempt"));
  const runs = [];
  for (const { databaseId, number, attempt: attempts } of list.toSorted((a, b) => a.number - b.number)) {
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      const one = ["run", "view", `${databaseId}`, "--repo", SOURCE, "--attempt", `${attempt}`];
      const info = JSON.parse(ask(...one, "--json", "url,headSha,startedAt,status,conclusion,jobs"));
      if (info.status !== "completed" || !["success", "failure"].includes(info.conclusion)) continue;
      // gh names the attempt in the address of a repeated run, or does not. Only the run's own address is kept.
      const run = toRun({ ...info, url: info.url.replace(/\/attempts\/\d+$/, ""), number, attempt, attempts }, ask(...one, "--log"));
      agree(info.jobs, run.checks);
      runs.push(run);
    }
  }
  return { repo: SOURCE, workflow: WORKFLOW, runs };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const all = collect();
  writeFileSync(new URL("../packages/core/data/runs.json", import.meta.url), JSON.stringify(all, null, 1) + "\n");
  for (const run of all.runs) {
    console.log(`run ${run.number}${run.attempt ? `, attempt ${run.attempt}` : ""} ${run.commit}: ${run.checks.filter((c) => c.ok).length} of ${run.checks.length} as intended`);
  }
}
