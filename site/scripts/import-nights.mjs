// Writes the nights that GitHub's clock started: each run of the night workflow with the event schedule, when it came, how it
// ended, and which jobs were red. B1 and B2 on /how/ are drawn from that file; the site never asks GitHub when it is built.
//
//   node scripts/import-nights.mjs
//
// It needs gh, signed in to any account that can read the public repo. Only full days are kept, up to the start of today in
// UTC; the page counts a start as dropped only a day later still. Runs by hand or by a push are none of them; a run that has not
// ended is kept with what it is doing.
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { gh } from "./import-runs.mjs";

export const SOURCE = "oplf-svg/cloud-labs";
export const WORKFLOW = "nightly-destroy.yml";
/** Since when the start times are on main (the commit that brought them, 24 November 2026). Before that there is nothing to wait for. */
export const SINCE = "2026-11-24T23:11:58Z";
const FILE = new URL("../packages/core/data/nights.json", import.meta.url);

/** The start of the day in UTC. */
export const dayOf = (moment) => `${new Date(moment).toISOString().slice(0, 10)}T00:00:00Z`;

/** Every run by the clock before `until`, the oldest first, with the jobs that were red. `ask` is gh, or a stand-in for it. */
export function collect(ask = gh, until = dayOf(Date.now())) {
  const runs = [];
  for (let page = 1; ; page += 1) {
    const { workflow_runs: some, total_count: total } = JSON.parse(ask("api", `repos/${SOURCE}/actions/workflows/${WORKFLOW}/runs?event=schedule&branch=main&per_page=100&page=${page}`));
    runs.push(...some);
    if (some.length < 100 || !(runs.length < total) || page >= 50) break;
  }
  const kept = runs
    .filter((run) => run.event === "schedule" && run.head_branch === "main" && run.created_at >= SINCE && run.created_at < until)
    .toSorted((a, b) => a.created_at.localeCompare(b.created_at) || a.run_number - b.run_number);
  return {
    repo: SOURCE,
    workflow: WORKFLOW,
    since: SINCE,
    until,
    runs: kept.map((run) => {
      if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(run.created_at)) throw new Error(`run ${run.run_number}: a time that is not in the expected form`);
      for (const value of [run.id, run.run_number, run.run_attempt]) if (!Number.isSafeInteger(value) || value < 1) throw new Error("a run's number that is not a number");
      // A run that has not ended yet is kept with what it is doing, so that its start time does not look dropped.
      const conclusion = run.status === "completed" ? run.conclusion : run.status;
      const red = run.status !== "completed" || run.conclusion === "success" ? [] : JSON.parse(ask("api", `repos/${SOURCE}/actions/runs/${run.id}/attempts/${run.run_attempt}/jobs?per_page=100`)).jobs.filter((job) => !["success", "skipped"].includes(job.conclusion)).map((job) => job.name).toSorted();
      if (!/^[a-z_]+$/.test(conclusion ?? "")) throw new Error(`run ${run.run_number}: no conclusion`);
      for (const name of red) if (!/^[a-z0-9-]+$/.test(name)) throw new Error(`run ${run.run_number}: a job's name that is not in the expected form`);
      return { number: run.run_number, attempt: run.run_attempt, created: run.created_at, conclusion, red };
    }),
  };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const nights = collect();
  writeFileSync(FILE, `${JSON.stringify(nights, null, 2)}\n`);
  console.log(`${nights.runs.length} runs by the clock, until ${nights.until}`);
}
