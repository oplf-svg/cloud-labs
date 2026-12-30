// Turns the public logs of the sign-in test into recordings.
//
//   node scripts/import-runs.mjs
//
// It needs gh, signed in to any account: the logs are public, but GitHub wants a sign-in to download them. Only the test's
// own words are taken. A line that looks like anything else stops the import, so nothing else can reach the site. Every
// attempt of a run is kept, because a failed run stays on record, and what is on file stays there.
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { PASSING, patience } from "./patient.mjs";

const SOURCE = "oplf-svg/cloud-labs";
const WORKFLOW = "sign-in.yml";
// Only main can sign in, since pull request 9. Before that a pull request could, and these seven were ours. No other run is
// taken that is not main's: a pull request can change what the test says.
const OURS = new Set([45378179269, 45379124198, 45380640301, 45381178412, 45383236941, 45398467442, 45433835416]);
const FILE = new URL("../packages/core/data/runs.json", import.meta.url);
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
  "call (?:claude-haiku-5-5|another model) as a workload",
  "use models in another way as a workload",
  "use a model as a pipeline",
];
// Not a sentence of the test: a job that ended red without saying what was wrong.
export const BROKE_OFF = "end with an answer";
export const WHAT = new RegExp(`^(?:${[...SENTENCES, BROKE_OFF].join("|")})$`);
const SAID = new RegExp(`^(?:${SENTENCES.join("|")})$`);
const GOT = new Set(["allowed", "denied", "yes", "nothing there"]);
// What the test prints when it got any other answer: a code, a status, or that there was none. It is never shown, because a
// cloud wrote it. The site says "an error".
const OTHER = /^(?:[A-Za-z][A-Za-z0-9._]{1,63}|HTTP [1-5][0-9]{2}|no answer|no error code|not allowed, but not denied|not always the same)$/;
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
    if (!SAID.test(what) || more !== undefined || ok !== (wanted === undefined) || (ok ? !known : !GOT.has(wanted)) || (!known && !OTHER.test(got))) {
      throw new Error("a line of the log is not in the expected form, so nothing was imported");
    }
    checks.push({ lane, time: Date.parse(time), what, got: known ? got : "error", ok, ...(ok ? {} : { wanted }) });
  }
  checks.sort((a, b) => a.time - b.time);
  return checks.map(({ time, ...check }) => ({ at: time - checks[0].time, ...check }));
}

/** Looks at how each job ended. A green one with a wrong answer or with none stops the import. One that is red without saying why is a wrong answer, so that it never looks like a good one. */
export function agree(jobs, checks) {
  const all = [...checks];
  for (const { id } of LANES) {
    const job = jobs.find((one) => one.name === id);
    const own = checks.filter((check) => check.lane === id);
    const wrong = own.some((check) => !check.ok);
    if (!job ? own.length > 0 : job.conclusion === "success" && (wrong || own.length === 0)) throw new Error(`the job of ${id} ended in another way than its answers say`);
    if (job && !["success", "cancelled", "skipped"].includes(job.conclusion) && !wrong) all.push({ at: checks.at(-1)?.at ?? 0, lane: id, what: BROKE_OFF, got: "error", ok: false, wanted: "yes" });
  }
  return all;
}

/** One attempt. `info.attempts` is how many the run had: a run that was never repeated needs no number. */
export function toRun(info, checks) {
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

// What gh says when it got no answer at all. It names the status when it got one, and then only the status counts.
const NOTHING = /i\/o timeout|TLS handshake timeout|connection (?:reset|refused|timed out)|unexpected EOF|: EOF\b|error connecting to|context deadline exceeded|Client\.Timeout|no such host/i;

// A try that runs into this still leaves room for one more within the minute.
export const TIMEOUT = 30_000;
// What says that there is no attestation, or that it does not hold. Anything else is not an answer to that question.
const NONE = /no attestations found|HTTP 404: Not Found \([^)]*\/attestations\/|verification failed|verifying with issuer/i;

/** gh, asked again after an answer that passes by itself. Only for questions: what is asked with this changes nothing. */
export function asker(run = execFileSync, patient = patience) {
  const once = (args) => {
    try {
      return run("gh", args, { encoding: "utf8", maxBuffer: 1 << 26, stdio: ["ignore", "pipe", "pipe"], timeout: TIMEOUT });
    } catch (problem) {
      const said = String(problem.stderr ?? "");
      const status = Number(/\bHTTP (\d{3})\b/.exec(said)?.[1]) || null;
      // Only the status is taken from what gh said: the rest may quote an answer.
      const error = new Error(`gh ${args.join(" ")}: no answer${status ? ` (HTTP ${status})` : ""}`);
      error.passing = status ? PASSING.includes(status) : problem.code === "ETIMEDOUT" || NOTHING.test(said);
      error.none = NONE.test(said);
      throw error;
    }
  };
  return (...args) => patient.sync(() => once(args), (problem) => problem.passing);
}
export const gh = asker();
/** The logs of those jobs that began. GitHub has none of the others, and asked for all at once it would give none at all. */
export const logs = (ask, source, jobs) => jobs.filter(({ steps }) => steps.length > 0).map(({ databaseId }) => ask("run", "view", "--repo", source, "--job", `${databaseId}`, "--log")).join("\n");

/** What is on file, and every attempt that came since, the oldest run first. `ask` is gh, or a stand-in for it. */
export function collect(ask = gh, old = []) {
  const list = JSON.parse(ask("run", "list", "--repo", SOURCE, "--workflow", WORKFLOW, "--limit", "200", "--json", "databaseId,number,attempt,event,headBranch"));
  const runs = [...old];
  for (const { databaseId, number, attempt: attempts, event, headBranch } of list.toSorted((a, b) => a.number - b.number)) {
    if (!OURS.has(databaseId) && !(headBranch === "main" && ["push", "schedule", "workflow_dispatch"].includes(event))) continue;
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      if (old.some((run) => run.number === number && (run.attempt ?? 1) === attempt)) continue;
      const one = ["run", "view", `${databaseId}`, "--repo", SOURCE, "--attempt", `${attempt}`];
      const info = JSON.parse(ask(...one, "--json", "headSha,startedAt,status,jobs"));
      if (info.status !== "completed") continue;
      const checks = agree(info.jobs, parseLog(logs(ask, SOURCE, info.jobs.filter(({ name }) => LANES.some(({ id }) => id === name)))));
      // One that was cancelled before it asked anything says nothing.
      if (checks.length > 0) runs.push(toRun({ ...info, url: `https://github.com/${SOURCE}/actions/runs/${databaseId}`, number, attempt, attempts }, checks));
    }
  }
  return { repo: SOURCE, workflow: WORKFLOW, runs: runs.toSorted((a, b) => a.number - b.number || (a.attempt ?? 1) - (b.attempt ?? 1)) };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const all = collect(gh, JSON.parse(readFileSync(FILE, "utf8")).runs);
  writeFileSync(FILE, JSON.stringify(all, null, 1) + "\n");
  for (const run of all.runs) {
    console.log(`run ${run.number}${run.attempt ? `, attempt ${run.attempt}` : ""} ${run.commit}: ${run.checks.filter((c) => c.ok).length} of ${run.checks.length} as intended`);
  }
}
