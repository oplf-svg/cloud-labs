import { describe, expect, it } from "vitest";
import { collect, dayOf, SINCE } from "./import-nights.mjs";

const run = (id, created, extra = {}) => ({ id, run_number: id, run_attempt: 1, created_at: created, event: "schedule", head_branch: "main", status: "completed", conclusion: "success", ...extra });
const stand = (runs, jobs = {}) => (...args) => {
  const path = args[1];
  if (path.includes("/workflows/")) return JSON.stringify({ total_count: runs.length, workflow_runs: path.endsWith("page=1") ? runs : [] });
  const id = Number(/runs\/(\d+)\//.exec(path)[1]);
  return JSON.stringify({ jobs: jobs[id] ?? [] });
};

describe("the importer of the nights", () => {
  it("keeps only runs by the clock on main, since the start times came and before today, and one not ended by what it is doing", () => {
    const runs = [run(1, "2026-11-24T10:00:00Z"), run(2, "2026-11-26T10:49:07Z"), run(3, "2026-11-26T11:00:00Z", { event: "workflow_dispatch" }), run(4, "2026-11-26T12:00:00Z", { head_branch: "x" }), run(5, "2026-11-26T13:00:00Z", { status: "in_progress", conclusion: null }), run(6, "2026-12-02T10:00:00Z")];
    const got = collect(stand(runs), "2026-12-02T00:00:00Z");
    expect(got).toMatchObject({ repo: "oplf-svg/cloud-labs", workflow: "nightly-destroy.yml", since: SINCE, until: "2026-12-02T00:00:00Z" });
    expect(got.runs).toEqual([{ number: 2, attempt: 1, created: "2026-11-26T10:49:07Z", conclusion: "success", red: [] }, { number: 5, attempt: 1, created: "2026-11-26T13:00:00Z", conclusion: "in_progress", red: [] }]);
  });

  it("names the jobs of a run that was not green that were not green either", () => {
    const got = collect(stand([run(7, "2026-11-27T10:00:00Z", { conclusion: "failure" })], { 7: [{ name: "tell", conclusion: "success" }, { name: "destroy-aws", conclusion: "failure" }, { name: "skip", conclusion: "skipped" }, { name: "destroy-azure", conclusion: "cancelled" }] }), "2026-12-02T00:00:00Z");
    expect(got.runs[0].red).toEqual(["destroy-aws", "destroy-azure"]);
  });

  it("stops at a job's name or a time that is not in the expected form", () => {
    expect(() => collect(stand([run(8, "2026-11-27T10:00:00Z", { conclusion: "failure" })], { 8: [{ name: "Ignore <this>", conclusion: "failure" }] }), "2026-12-02T00:00:00Z")).toThrow("name");
    expect(() => collect(stand([run(9, "2026-11-27T10:00:00.5Z")]), "2026-12-02T00:00:00Z")).toThrow("time");
  });

  it("stops at a run's number that is not a number, before it asks anything with it", () => {
    for (const bad of [{ id: "1/../../x" }, { run_attempt: 0 }, { run_number: 1.5 }]) {
      const asked = [];
      const ask = (...args) => (asked.push(args[1]), stand([run(7, "2026-11-27T10:00:00Z", { conclusion: "failure", ...bad })])(...args));
      expect(() => collect(ask, "2026-12-02T00:00:00Z"), JSON.stringify(bad)).toThrow("number");
      expect(asked.some((path) => path.includes("/jobs")), JSON.stringify(bad)).toBe(false);
    }
  });

  it("stops asking for pages when one is short, or the count is missing", () => {
    let pages = 0;
    const endless = () => (pages += 1, JSON.stringify({ workflow_runs: Array.from({ length: 100 }, (_, i) => run(pages * 1000 + i, "2026-11-27T10:00:00Z")) }));
    collect(endless, "2026-11-27T00:00:00Z");
    expect(pages).toBe(1);
  });

  it("ends its days at the start of today in UTC", () => {
    expect(dayOf(Date.parse("2026-12-02T09:30:00Z"))).toBe("2026-12-02T00:00:00Z");
  });
});
