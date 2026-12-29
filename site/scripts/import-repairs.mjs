// What the software saw go wrong in cloud-labs, and what it put right by itself: /hands-off/ is drawn from the file written here.
//
//   node scripts/import-repairs.mjs
//
// It reads only GitHub's public answers, and asks only about what is new, because GitHub limits the questions an hour. With GH_TOKEN
// set, as in the weekly import, it asks about runs and files with it, and still about issues as anybody would: that token may not
// read issues. Two things are read:
// - the issues of the repair App (.github/scripts/watch.py), known by the App's id as their author and never by a name;
// - the runs that deploy a receiver with an undo (UNDOS), since that undo went in, because an undo can be over before the watcher ever
//   looks.
// A rehearsal is told apart by the file that orders it, the receiver's own settings as they stood in the run's own commit, which the
// run reads and acts on. No title and no label says so. Anything that is not in the expected form stops the import, and so does
// an issue on file that GitHub no longer lists: then nothing is written. A run once read stays on file, also when GitHub has
// dropped it since.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

export const SOURCE = "oplf-svg/cloud-labs";
/** The App oplf-svg-repair, as the author of an issue. */
export const APP_ID = 373231382;
/** The first run of the watcher. Before it nothing is counted. */
export const WATCHED_SINCE = "2026-12-24T16:55:46Z";
/** The receivers with an undo: the workflow that deploys each, the file that can order a rehearsal, and the merge that brought the undo. */
export const UNDOS = {
  aws: { workflow: "live-aws", settings: "live-aws/live-aws.json", since: "2026-12-25T21:47:11Z" },
  azure: { workflow: "live", settings: "live/live.json", since: "2026-12-28T18:31:54Z" },
};
const FILE = new URL("../evidence/repairs.json", import.meta.url);
const HOME = `https://github.com/${SOURCE}`;
/** The kinds of .github/scripts/watch.py, and the row of the page that each is counted in. A test holds the two lists together. */
export const ROWS = {
  "lost-events": "lost", "package-notice": "packages",
  "not-arrived": "release", undone: "release", "undo-failed": "release",
  "live-differs": "other", "once-broken": "other", "firewall-open": "other", "zone-wrong": "other", "waits-for-owner": "other", "not-approved": "other", "did-not-run": "other", "resend-broken": "other", unknown: "other",
  rehearsal: "rehearsal",
};
const TIME = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/;
const LINK = new RegExp(`^${HOME}/(?:issues/\\d+|pull/\\d+|actions/runs/\\d+(?:/attempts/\\d+)?)$`);
const MARK = /^<!-- watch ([a-z-]+)\|([a-z0-9-]{0,40})\|[A-Za-z0-9 ()_./,-]{0,100}\|\d+ since \S+ said \d{4}-\d\d-\d\d -->\r?\n/;

const whole = (value) => {
  if (!Number.isSafeInteger(value) || value < 1) throw new Error("a number of GitHub's that is not a number");
  return value;
};
const time = (value) => {
  if (typeof value !== "string" || !TIME.test(value)) throw new Error("a time that is not in the expected form");
  return value;
};

/** The token for a question: only about runs and files, which the weekly import's token may read, and never about anything else. */
export const keyFor = (path, token) => (token && /^\/(?:actions|contents)\//.test(path) ? { authorization: `Bearer ${token}` } : {});

/** GitHub's public answer. */
export async function anybody(path) {
  const headers = { accept: "application/vnd.github+json", "user-agent": "import-repairs", "x-github-api-version": "2022-11-28", ...keyFor(path, process.env.GH_TOKEN) };
  const answer = await fetch(`https://api.github.com/repos/${SOURCE}${path}`, { headers, redirect: "error" });
  if (!answer.ok) throw new Error(`GitHub answered ${answer.status} to ${path.split("?")[0]}${answer.status === 403 || answer.status === 429 ? " (too many questions in an hour: try later)" : ""}`);
  return answer.json();
}

/** Every page of a list. `of` takes the list out of an answer. */
async function all(ask, path, of = (answer) => answer) {
  const found = [];
  for (let page = 1; page <= 50; page += 1) {
    const some = of(await ask(`${path}${path.includes("?") ? "&" : "?"}per_page=100&page=${page}`));
    found.push(...some);
    if (some.length < 100) return found;
  }
  throw new Error(`more than fifty pages of ${path.split("?")[0]}`);
}

/** Whether a person did anything in this timeline. Who was assigned does not count, who did it does; nobody known counts as a person. */
export const byPerson = (timeline) => timeline.some((event) => (event.actor ?? event.user)?.type !== "Bot");

/** The App's issues. One on file that has not changed is not asked about again. */
async function issuesOf(ask, old) {
  const mine = (await all(ask, "/issues?state=all")).filter((issue) => issue.user?.id === APP_ID && !issue.pull_request);
  const gone = old.filter(({ number }) => !mine.some((issue) => issue.number === number));
  if (gone.length > 0) throw new Error(`fewer issues than last time: ${gone.map(({ number }) => number).join(", ")} on file and no longer listed`);
  let watch;
  const found = [];
  for (const issue of mine.toSorted((a, b) => a.number - b.number)) {
    const kept = old.find(({ number }) => number === issue.number);
    if (kept && kept.updated === issue.updated_at) {
      found.push(kept);
      continue;
    }
    const mark = MARK.exec(issue.body ?? "");
    if (!mark || !Object.hasOwn(ROWS, mark[1])) throw new Error(`issue ${issue.number} of the App is not in the expected form`);
    const number = whole(issue.number);
    const opened = time(issue.created_at);
    let opener = kept?.opener ?? null;
    if (!kept) {
      // The run of the watcher during which it was opened, which says whether the clock or a person started that run.
      watch ??= (await ask("/actions/workflows/watch.yml/runs?branch=main&per_page=100")).workflow_runs;
      const run = watch.find((one) => one.run_started_at <= opened && opened <= one.updated_at);
      if (run) opener = { url: `${HOME}/actions/runs/${whole(run.id)}`, byHand: run.event === "workflow_dispatch" };
    }
    found.push({
      number, url: `${HOME}/issues/${number}`, kind: mark[1], workflow: mark[2], opened,
      closed: issue.state === "closed" ? time(issue.closed_at) : null, updated: time(issue.updated_at),
      person: byPerson(await all(ask, `/issues/${number}/timeline`)),
      runs: [...new Set([...issue.body.matchAll(new RegExp(`${HOME}/actions/runs/(\\d+)`, "g"))].map((hit) => Number(hit[1])))],
      opener,
    });
  }
  return found;
}

/** What one attempt of a run that deploys a receiver did, from how its jobs ended. The jobs have the same names on each cloud. */
async function attemptOf(ask, cloud, run, attempt) {
  const id = whole(run.id);
  const { jobs } = await ask(`/actions/runs/${id}/attempts/${attempt}/jobs?per_page=100`);
  const job = (name) => jobs.find((one) => one.name === name);
  const ended = (name, how) => job(name)?.conclusion === how;
  const deploy = job("deploy");
  const deployed = ["success", "failure"].includes(deploy?.conclusion) && deploy.steps.length > 0;
  // The job probe-again starts only when the job undo says that the version before answers again. In a run that
  // was cancelled while it waited for a person every later job says cancelled, and nothing happened.
  const undone = ended("undo", "success") && job("probe-again") !== undefined && !ended("probe-again", "skipped");
  const undoFailed = ended("undo", "failure");
  let rehearsal = null;
  let approved = [];
  if (deployed) {
    if (!/^[0-9a-f]{40}$/.test(run.head_sha)) throw new Error(`run ${id}: no commit`);
    const file = await ask(`/contents/${UNDOS[cloud].settings}?ref=${run.head_sha}`);
    const settings = JSON.parse(Buffer.from(file.content, "base64").toString("utf8"));
    const ordered = settings.rehearsal;
    if (ordered && ordered.digest === settings.image?.digest) rehearsal = { number: whole(ordered.number), fails: ordered.fails === "deploy" ? "deploy" : "arrival" };
  }
  // Who approved what is kept for the whole run: an approval of the undo would mean that it did not act alone.
  if (rehearsal || undone || undoFailed) approved = [...new Set((await ask(`/actions/runs/${id}/approvals`)).filter((one) => one.state === "approved").flatMap((one) => one.environments.map(({ name }) => name)))].toSorted();
  const failed = ["arrived", "deploy"].map(job).find((one) => one?.conclusion === "failure");
  return {
    cloud, run: id, attempt, url: `${HOME}/actions/runs/${id}/attempts/${attempt}`, started: time(run.run_started_at), deployed, rehearsal, approved,
    failed: failed ? time(failed.completed_at) : null,
    arrivalFailed: ended("arrived", "failure"),
    undone, undoFailed,
    undoEnded: undone || undoFailed ? time(job("undo").completed_at) : null,
    confirmed: undone && ended("undo", "success") && ended("arrived-again", "success"),
    againFailed: ended("arrived-again", "failure"),
  };
}

/** Every attempt of a deploy of a receiver since its undo went in. One on file is not asked about again. */
async function attemptsOf(ask, old) {
  const found = [...old];
  for (const cloud of Object.keys(UNDOS)) await addAttempts(ask, cloud, found);
  return found.toSorted((a, b) => a.started.localeCompare(b.started) || a.run - b.run || a.attempt - b.attempt);
}

async function addAttempts(ask, cloud, found) {
  const { workflow, since } = UNDOS[cloud];
  const runs = await all(ask, `/actions/workflows/${workflow}.yml/runs?branch=main&created=${encodeURIComponent(`>=${since}`)}`, (answer) => answer.workflow_runs);
  for (const run of runs) {
    // The clock deploys nothing, and a run that is not over is asked next time.
    if (!["push", "workflow_dispatch"].includes(run.event) || run.head_branch !== "main" || run.created_at < since || run.status !== "completed") continue;
    for (let attempt = 1; attempt <= whole(run.run_attempt); attempt += 1) {
      if (!found.some((one) => one.run === run.id && one.attempt === attempt)) found.push(await attemptOf(ask, cloud, run, attempt));
    }
  }
}

/**
 * What is counted: [{row, kind, cloud, opened, closed, by, url, issue, run, rehearsal}]. `by` is "alone" only where a step of software is
 * shown to have put it right, with no approval of that step and nothing of a person on its issue; today only the undo can. "open":
 * its issue is still open. "not": it is over or not, and no repair by software is shown.
 */
export function repairs(issues, attempts) {
  const counted = [];
  const merged = new Set();
  const rehearsed = (one) => one.rehearsal !== null && one.deployed;
  const listed = (issue, one) => (rehearsed(one) ? ROWS[issue.kind] === "rehearsal" : ROWS[issue.kind] === "release") && issue.runs.includes(one.run);
  // What says that a version was undone, and a red run of a rehearsal, is also printed by later looks and deploys, whose runs the
  // issue then lists. Such an issue of a receiver is about the undo before it on the same cloud, and is not a second trouble.
  const about = new Map();
  for (const issue of issues) {
    if (!["undone", "rehearsal"].includes(issue.kind) || attempts.some((one) => listed(issue, one))) continue;
    const before = attempts.filter((one) => UNDOS[one.cloud].workflow === issue.workflow && one.undone && one.undoEnded <= issue.opened && rehearsed(one) === (issue.kind === "rehearsal"));
    const last = before.toSorted((a, b) => a.undoEnded.localeCompare(b.undoEnded)).at(-1);
    if (last) about.set(issue.number, last);
  }
  for (const one of attempts) {
    const rehearsal = rehearsed(one);
    if (!rehearsal && !(one.undone || one.undoFailed || one.arrivalFailed || one.againFailed)) continue;
    const told = issues.filter((issue) => listed(issue, one) || about.get(issue.number) === one);
    for (const issue of told) merged.add(issue.number);
    const alone = one.confirmed && !one.approved.includes("undo") && !told.some((issue) => issue.person);
    counted.push({
      row: rehearsal ? "rehearsal" : "release", kind: rehearsal ? "rehearsal" : "release", cloud: one.cloud,
      opened: one.failed ?? one.started, closed: alone ? one.undoEnded : null,
      by: alone ? "alone" : told.some((issue) => issue.closed === null) ? "open" : "not",
      url: one.url, issue: told[0]?.url ?? null, run: one.run,
      rehearsal: rehearsal ? { ...one.rehearsal, approved: one.approved, seconds: alone && one.failed ? (Date.parse(one.undoEnded) - Date.parse(one.failed)) / 1000 : null } : null,
    });
  }
  for (const issue of issues) {
    if (merged.has(issue.number)) continue;
    const row = ROWS[issue.kind];
    counted.push({ row, kind: issue.kind, cloud: null, opened: issue.opened, closed: issue.closed, by: issue.closed === null ? "open" : "not", url: issue.url, issue: issue.url, run: null, rehearsal: null });
  }
  return checked(counted.toSorted((a, b) => a.opened.localeCompare(b.opened) || a.url.localeCompare(b.url)));
}

/** Nothing is counted that nobody can open. */
export function checked(entries) {
  for (const entry of entries) {
    if (!LINK.test(entry.url ?? "") || (entry.issue !== null && !LINK.test(entry.issue))) throw new Error("a number without a link is refused");
  }
  return entries;
}

/** The whole file. `ask` is GitHub's public API, or a stand-in for it. */
export async function collect(ask = anybody, old = { issues: [], attempts: [] }, now = new Date()) {
  const issues = await issuesOf(ask, old.issues);
  const attempts = await attemptsOf(ask, old.attempts);
  return { repo: SOURCE, until: `${now.toISOString().slice(0, 19)}Z`, watchedSince: WATCHED_SINCE, undoSince: Object.fromEntries(Object.entries(UNDOS).map(([cloud, { since }]) => [cloud, since])), issues, attempts, entries: repairs(issues, attempts) };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const file = await collect(anybody, existsSync(FILE) ? JSON.parse(readFileSync(FILE, "utf8")) : undefined);
  writeFileSync(FILE, `${JSON.stringify(file, null, 1)}\n`);
  console.log(`${file.issues.length} issues of the App, ${file.attempts.length} attempts of the receivers' deploys, ${file.entries.length} counted, until ${file.until}`);
}
