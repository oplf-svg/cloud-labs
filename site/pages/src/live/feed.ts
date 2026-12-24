// What the page takes from GitHub's answers about the runs of cloud-labs, and how it puts runs next to the clock's times.
// GitHub's answer is read by a browser that anyone could point at another answer, so nothing of it is trusted: only known
// names, known words and times that parse get through. Anything else becomes "unknown", and is shown as such.

export const REPO = "oplf-svg/cloud-labs";
export const API = `https://api.github.com/repos/${REPO}/actions`;
export const RUNS_URL = `${API}/runs?per_page=100`;
export const WORKFLOWS_URL = `${API}/workflows`;
/** As many runs as one answer can hold. An answer this long may not reach back over the whole window. */
export const PAGE = 100;

// live and live-aws deploy the live feed: the receivers that /live/ asks (.github/workflows/live.yml and live-aws.yml). A deploy of a
// receiver starts probe, which does nothing, to see its news arrive.
export const WORKFLOWS = ["ci", "site", "sign-in", "nightly-destroy", "cost", "live", "live-aws", "probe"] as const;
export const EVENTS = ["schedule", "push", "workflow_dispatch", "pull_request"] as const;
export const RESULTS = ["success", "failure", "cancelled", "skipped", "timed_out", "action_required", "startup_failure", "neutral", "stale", "running", "waiting"] as const;
export const STATES = ["active", "disabled_manually", "disabled_inactivity"] as const;

type Known<T extends readonly string[]> = T[number] | "unknown";
export type Workflow = Known<typeof WORKFLOWS>;
export type Event = Known<typeof EVENTS>;
export type Result = Known<typeof RESULTS>;
export type State = Known<typeof STATES>;

export interface Run {
  id: string;
  workflow: Workflow;
  event: Event;
  result: Result;
  attempt: number;
  /** When GitHub made it, when it began, and when it last changed: ISO times in UTC. */
  created: string;
  started: string | null;
  updated: string;
}

const known = <T extends readonly string[]>(list: T, value: unknown): Known<T> => (typeof value === "string" && list.includes(value) ? (value as T[number]) : "unknown");
/** A time as GitHub writes it, and nothing else: also no 31 February, which a parser would roll over into March. */
const time = (value: unknown): string | null =>
  typeof value === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString() === value.replace("Z", ".000Z") ? value : null;
/** The workflow from its file's path, which GitHub sets and a run cannot name itself. */
const workflowOf = (path: unknown): Workflow => {
  const hit = typeof path === "string" ? /^\.github\/workflows\/([a-z-]+)\.yml(?:@[\w./-]+)?$/.exec(path) : null;
  return known(WORKFLOWS, hit?.[1]);
};

function resultOf(status: unknown, conclusion: unknown): Result {
  if (status === "completed") return known(RESULTS, conclusion);
  if (status === "in_progress") return "running";
  if (status === "queued" || status === "waiting" || status === "pending" || status === "requested") return "waiting";
  return "unknown";
}

/** Whether GitHub's answer held as many runs as one answer can, before anything was left out. */
export const isFull = (answer: unknown) => Array.isArray((answer as { workflow_runs?: unknown })?.workflow_runs) && (answer as { workflow_runs: unknown[] }).workflow_runs.length >= PAGE;

/** The runs in GitHub's answer that the page can show, newest first. A run without an id or a time is left out. */
export function filterRuns(answer: unknown): Run[] {
  const list = (answer as { workflow_runs?: unknown })?.workflow_runs;
  if (!Array.isArray(list)) throw new Error("GitHub's answer has no list of runs");
  const runs: Run[] = [];
  for (const item of list.slice(0, PAGE)) {
    const run = (item ?? {}) as Record<string, unknown>;
    const id = typeof run["id"] === "number" && Number.isSafeInteger(run["id"]) && run["id"] > 0 ? String(run["id"]) : null;
    const created = time(run["created_at"]);
    const updated = time(run["updated_at"]);
    if (!id || !created || !updated) continue;
    const attempt = typeof run["run_attempt"] === "number" && Number.isInteger(run["run_attempt"]) && run["run_attempt"] >= 1 && run["run_attempt"] < 100 ? run["run_attempt"] : 1;
    runs.push({ id, workflow: workflowOf(run["path"]), event: known(EVENTS, run["event"]), result: resultOf(run["status"], run["conclusion"]), attempt, created, started: time(run["run_started_at"]), updated });
  }
  // At the same second, the higher number first: as numbers, so that 10 comes before 5.
  return runs.sort((a, b) => b.created.localeCompare(a.created) || b.id.length - a.id.length || b.id.localeCompare(a.id));
}

/** Whether each workflow is switched on, from GitHub's answer about the workflows. */
export function filterWorkflows(answer: unknown): Partial<Record<Workflow, State>> {
  const list = (answer as { workflows?: unknown })?.workflows;
  if (!Array.isArray(list)) throw new Error("GitHub's answer has no list of workflows");
  const states: Partial<Record<Workflow, State>> = {};
  for (const item of list) {
    const workflow = workflowOf((item as Record<string, unknown>)?.["path"]);
    if (workflow !== "unknown") states[workflow] = known(STATES, (item as Record<string, unknown>)["state"]);
  }
  return states;
}

/** The address of a run on GitHub, made from its number only. */
export const runUrl = (run: Pick<Run, "id">) => (/^\d{1,20}$/.test(run.id) ? `https://github.com/${REPO}/actions/runs/${run.id}` : `https://github.com/${REPO}/actions`);

/** The times of a workflow file that has a time of day, as "HH:MM" in UTC. A schedule in any other form stops the build. */
export function cronTimes(file: string): string[] {
  const lines = file.split("\n").filter((line) => /^\s*-\s*cron:/.test(line));
  if (lines.length === 0) throw new Error("no schedule in this workflow file");
  return lines
    .map((line) => {
      const hit = /^\s*-\s*cron:\s*"(\d{1,2}) (\d{1,2}) \* \* \*"\s*$/.exec(line);
      if (!hit || Number(hit[1]) > 59 || Number(hit[2]) > 23) throw new Error(`a schedule that this page cannot read: ${line.trim()}`);
      return `${hit[2]!.padStart(2, "0")}:${hit[1]!.padStart(2, "0")}`;
    })
    .sort();
}

export interface Expected {
  workflow: Workflow;
  times: string[];
}

/** outside: before the oldest run of a full answer from GitHub. unheard: before the oldest run that a receiver holds, which knows
 * only what came after the webhook was added and while its cloud was on. Neither is judged. */
export type SlotState = "started" | "not-yet" | "not-started" | "outside" | "unheard";
export interface Slot {
  workflow: Workflow;
  /** When the clock should have started it, ISO in UTC. */
  due: string;
  state: SlotState;
  run?: Run;
  /** Minutes after the time, for a run that came. */
  late?: number;
}
export interface Day {
  /** The day in UTC, YYYY-MM-DD. */
  date: string;
  slots: Slot[];
}

const DAY = 24 * 60 * 60 * 1000;

/**
 * The clock's times of the last days next to the scheduled runs that came. GitHub does not say which time a run belongs to,
 * so each scheduled run, in the order they came, takes the first free time of its workflow on its own day (UTC), or else the
 * latest free time before it, at most two days earlier. So a start that GitHub dropped stays free and is seen, and the runs
 * after it do not move. A time counts as not started only when its day is over and 24 hours more have passed, because GitHub
 * has started runs more than ten hours late. When GitHub's answer was full, a time before its oldest run is outside it. A
 * receiver's answer (`heard`) knows nothing from before its oldest run, full or not, so a time before it that no run took is
 * unheard, never not started; with no run at all, every time is.
 */
export function matchDays(expected: Expected[], runs: Run[], now: string, full = false, days = 7, heard = false): Day[] {
  const at = Date.parse(now);
  const dayOf = (moment: number) => Date.UTC(new Date(moment).getUTCFullYear(), new Date(moment).getUTCMonth(), new Date(moment).getUTCDate());
  const today = dayOf(at);
  const oldest = runs.length > 0 ? Math.min(...runs.map((run) => Date.parse(run.created))) : at;
  const seenFrom = heard || (full && runs.length > 0) ? oldest : -Infinity;
  const all: Array<Slot & { at: number; day: number }> = [];
  for (let i = days - 1; i >= 0; i -= 1) {
    const date = today - i * DAY;
    for (const { workflow, times } of expected) {
      for (const hhmm of times) {
        const due = date + (Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3))) * 60000;
        if (due <= at) all.push({ workflow, due: new Date(due).toISOString().replace(".000Z", "Z"), state: "not-yet", at: due, day: date });
      }
    }
  }
  all.sort((a, b) => a.at - b.at);
  const scheduled = runs.filter((run) => run.event === "schedule").sort((a, b) => a.created.localeCompare(b.created));
  for (const run of scheduled) {
    const came = Date.parse(run.created);
    const free = all.filter((slot) => slot.workflow === run.workflow && slot.state === "not-yet" && slot.at <= came && came - slot.at < 2 * DAY);
    const slot = free.find((one) => one.day === dayOf(came)) ?? free[free.length - 1];
    if (slot) Object.assign(slot, { state: "started", run, late: Math.floor((came - slot.at) / 60000) });
  }
  // Only after the runs took their times, so that the oldest run still takes its own, which came before it.
  for (const slot of all) if (slot.state === "not-yet" && slot.at < seenFrom) slot.state = heard ? "unheard" : "outside";
  for (const slot of all) if (slot.state === "not-yet" && at >= slot.day + 2 * DAY) slot.state = "not-started";
  const result: Day[] = [];
  for (let i = 0; i < days; i += 1) {
    const date = today - i * DAY;
    result.push({ date: new Date(date).toISOString().slice(0, 10), slots: all.filter((slot) => slot.day === date).map(({ at: _at, day: _day, ...slot }) => slot) });
  }
  return result;
}
