import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { APP_ID, byPerson, checked, collect, keyFor, repairs, ROWS } from "./import-repairs.mjs";

const HOME = "https://github.com/oplf-svg/cloud-labs";
const APP = { id: APP_ID, type: "Bot", login: "oplf-svg-repair[bot]" };
const PERSON = { id: 7, type: "User", login: "somebody" };
const DIGEST = `sha256:${"a".repeat(64)}`;
const NOW = new Date("2026-12-28T00:00:00.000Z");

const issue = (number, kind, extra = {}) => ({
  number, user: APP, state: "closed", created_at: "2026-12-26T01:00:00Z", closed_at: "2026-12-26T02:00:00Z", updated_at: "2026-12-26T02:00:00Z",
  body: `<!-- watch ${kind}|live-aws|arrived|0 since 2026-12-26T01:00:00Z said 2026-12-26 -->\nWords.\n\n- ${HOME}/actions/runs/${extra.of ?? 900}\n`,
  ...extra,
});
const run = (id, extra = {}) => ({ id, event: "push", head_branch: "main", status: "completed", run_attempt: 1, created_at: "2026-12-26T01:00:00Z", run_started_at: "2026-12-26T01:00:00Z", head_sha: "b".repeat(40), ...extra });
const job = (name, conclusion = "success", at = "2026-12-26T01:10:00Z") => ({ name, conclusion, completed_at: at, steps: ["skipped", "cancelled"].includes(conclusion) ? [] : [{}] });
const GREEN = [job("deploy"), job("arrived"), job("undo"), job("probe-again", "skipped"), job("arrived-again", "skipped")];
const UNDONE = [job("deploy"), job("arrived", "failure", "2026-12-26T01:14:00Z"), job("undo", "success", "2026-12-26T01:14:19Z"), job("probe-again"), job("arrived-again")];

/** GitHub's public API, as far as the importer asks it. */
function stand({ issues = [], timelines = {}, runs = [], azure = [], jobs = {}, rehearsal, approvals = [{ state: "approved", environments: [{ name: "live-aws" }], user: PERSON }], watch = [] } = {}) {
  const asked = [];
  const ask = async (path) => {
    asked.push(path);
    if (path.startsWith("/issues?")) return path.endsWith("page=1") ? issues : [];
    const number = /^\/issues\/(\d+)\/timeline/.exec(path);
    if (number) return timelines[number[1]] ?? [{ event: "closed", actor: APP }];
    if (path.startsWith("/actions/workflows/watch.yml/")) return { workflow_runs: watch };
    if (path.startsWith("/actions/workflows/live-aws.yml/")) return { workflow_runs: path.endsWith("page=1") ? runs : [] };
    if (path.startsWith("/actions/workflows/live.yml/")) return { workflow_runs: path.endsWith("page=1") ? azure : [] };
    const attempt = /^\/actions\/runs\/(\d+)\/attempts\/\d+\/jobs/.exec(path);
    if (attempt) return { jobs: jobs[attempt[1]] ?? GREEN };
    if (/^\/contents\/(?:live-aws\/live-aws|live\/live)\.json\?/.test(path)) return { content: Buffer.from(JSON.stringify({ image: { digest: DIGEST }, rehearsal })).toString("base64") };
    if (path.endsWith("/approvals")) return approvals;
    throw new Error(`not asked for in a test: ${path}`);
  };
  return Object.assign(ask, { asked });
}

describe("the importer of what was put right", () => {
  it("counts the issues of the App by its id, and no other with the same first line", async () => {
    const other = issue(2, "lost-events", { user: { ...PERSON, login: "oplf-svg-repair[bot]" } });
    const file = await collect(stand({ issues: [issue(1, "lost-events"), other, issue(3, "lost-events", { pull_request: {} })] }), undefined, NOW);
    expect(file.issues.map(({ number }) => number)).toEqual([1]);
    expect(file.entries).toEqual([{ row: "lost", kind: "lost-events", opened: "2026-12-26T01:00:00Z", closed: "2026-12-26T02:00:00Z", by: "not", url: `${HOME}/issues/1`, issue: `${HOME}/issues/1`, run: null, cloud: null, rehearsal: null }]);
    expect(file.until).toBe("2026-12-28T00:00:00Z");
  });

  it("never calls an issue repaired by itself because nobody touched it", async () => {
    const file = await collect(stand({ issues: [issue(1, "live-differs"), issue(2, "package-notice", { state: "open", closed_at: null })] }), undefined, NOW);
    expect(file.entries.map(({ row, by }) => [row, by])).toEqual([["other", "not"], ["packages", "open"]]);
  });

  it("sees what a person did, by who acted and not by who is assigned", () => {
    expect(byPerson([{ event: "assigned", actor: APP, assignee: PERSON }, { event: "closed", actor: APP }])).toBe(false);
    for (const event of [{ event: "closed", actor: PERSON }, { event: "commented", user: PERSON }, { event: "closed" }]) expect(byPerson([event]), event.event).toBe(true);
  });

  it("counts an undo as by itself only when it moved back, the test after it passed, and no person was in it", async () => {
    const counted = async (more) => (await collect(stand({ runs: [run(900)], jobs: { 900: UNDONE }, ...more }), undefined, NOW)).entries;
    expect(await counted()).toMatchObject([{ row: "release", by: "alone", closed: "2026-12-26T01:14:19Z", url: `${HOME}/actions/runs/900/attempts/1` }]);
    expect(await counted({ approvals: [{ state: "approved", environments: [{ name: "undo" }] }] })).toMatchObject([{ by: "not" }]);
    // One thing seen once: the run, with the issue about it, and what a person did on that issue counts.
    expect(await counted({ issues: [issue(1, "not-arrived")] })).toMatchObject([{ row: "release", by: "alone", issue: `${HOME}/issues/1` }]);
    expect(await counted({ issues: [issue(1, "undone")], timelines: { 1: [{ event: "commented", user: PERSON }] } })).toMatchObject([{ by: "not" }]);
  });

  it("counts an issue that lists only later runs with the undo before it, and not a second time", async () => {
    const later = (kind) => issue(1, kind, { of: 901, created_at: "2026-12-26T03:00:00Z" });
    const real = await collect(stand({ runs: [run(900)], jobs: { 900: UNDONE }, issues: [later("undone")] }), undefined, NOW);
    expect(real.entries).toMatchObject([{ row: "release", run: 900, issue: `${HOME}/issues/1` }]);
    expect(real.entries).toHaveLength(1);
    const made = await collect(stand({ runs: [run(900)], jobs: { 900: UNDONE }, rehearsal: { number: 1, digest: DIGEST }, issues: [later("rehearsal")] }), undefined, NOW);
    expect(made.entries).toMatchObject([{ row: "rehearsal", run: 900, issue: `${HOME}/issues/1` }]);
    expect(made.entries).toHaveLength(1);
  });

  it("counts the undo on Azure as well, from its own file and only since it went in", async () => {
    const later = { created_at: "2026-12-28T19:00:00Z", run_started_at: "2026-12-28T19:00:00Z" };
    const ask = stand({ azure: [run(950, later), run(949, { created_at: "2026-12-28T18:00:00Z" })], jobs: { 950: UNDONE }, rehearsal: { number: 1, digest: DIGEST }, approvals: [{ state: "approved", environments: [{ name: "live" }], user: PERSON }] });
    const file = await collect(ask, undefined, NOW);
    expect(file.entries).toMatchObject([{ row: "rehearsal", cloud: "azure", by: "alone", run: 950, rehearsal: { number: 1, approved: ["live"], seconds: 19 } }]);
    expect(file.entries).toHaveLength(1);
    expect(ask.asked.filter((path) => path.startsWith("/contents/"))).toEqual([`/contents/live/live.json?ref=${"b".repeat(40)}`]);
  });

  it("does not take an issue about one cloud for the undo on the other", async () => {
    const about = issue(1, "undone", { of: 999, created_at: "2026-12-29T03:00:00Z", body: `<!-- watch undone|live|look|0 since 2026-12-29T01:00:00Z said 2026-12-29 -->\nWords.\n\n- ${HOME}/actions/runs/999\n` });
    const later = { created_at: "2026-12-28T19:00:00Z", run_started_at: "2026-12-28T19:00:00Z" };
    const file = await collect(stand({ runs: [run(900)], azure: [run(950, later)], jobs: { 900: UNDONE, 950: UNDONE }, issues: [about] }), undefined, NOW);
    expect(file.entries.map(({ cloud, issue: told }) => [cloud, told])).toEqual([["aws", `${HOME}/issues/1`], ["azure", `${HOME}/issues/1`]].map(([cloud, told]) => [cloud, cloud === "azure" ? told : null]));
  });

  it("keeps a run on file that GitHub no longer lists", async () => {
    const first = await collect(stand({ runs: [run(900)], jobs: { 900: UNDONE } }), undefined, NOW);
    expect((await collect(stand(), first, NOW)).entries).toEqual(first.entries);
  });

  it("counts nothing for a green undo that had nothing to do, and no release as taken back where the undo failed", async () => {
    expect((await collect(stand({ runs: [run(900)] }), undefined, NOW)).entries).toEqual([]);
    const failed = [job("deploy", "failure"), job("undo", "failure"), job("probe-again", "skipped")];
    expect((await collect(stand({ runs: [run(900)], jobs: { 900: failed } }), undefined, NOW)).entries).toMatchObject([{ row: "release", by: "not" }]);
  });

  it("counts nothing for a run that was cancelled while it waited for a person", async () => {
    const cancelled = ["deploy", "probe", "arrived", "undo", "probe-again", "arrived-again"].map((name) => job(name, "cancelled"));
    for (const where of ["runs", "azure"]) {
      const file = await collect(stand({ [where]: [run(900, { created_at: "2026-12-28T19:00:00Z" })], jobs: { 900: cancelled } }), undefined, NOW);
      expect(file.attempts).toMatchObject([{ deployed: false, undone: false, undoFailed: false }]);
      expect(file.entries).toEqual([]);
    }
  });

  it("tells a rehearsal by the file in the run's own commit, and counts it apart", async () => {
    const ordered = { number: 1, digest: DIGEST };
    const file = await collect(stand({ runs: [run(900)], jobs: { 900: UNDONE }, rehearsal: ordered, issues: [issue(1, "rehearsal")] }), undefined, NOW);
    expect(file.entries).toMatchObject([{ row: "rehearsal", by: "alone", issue: `${HOME}/issues/1`, rehearsal: { number: 1, fails: "arrival", approved: ["live-aws"], seconds: 19 } }]);
    expect(file.entries).toHaveLength(1);
    // For another image it orders nothing, whatever it is called.
    const other = await collect(stand({ runs: [run(900, { display_title: "Order rehearsal 1" })], jobs: { 900: UNDONE }, rehearsal: { number: 1, digest: "sha256:0" } }), undefined, NOW);
    expect(other.entries).toMatchObject([{ row: "release", rehearsal: null }]);
  });

  it("counts a rehearsal that did not work, and one that nothing on an issue tells of", async () => {
    const file = await collect(stand({ runs: [run(900)], rehearsal: { number: 2, digest: DIGEST, fails: "deploy" } }), undefined, NOW);
    expect(file.entries).toMatchObject([{ row: "rehearsal", by: "not", rehearsal: { number: 2, fails: "deploy", seconds: null } }]);
  });

  it("asks nothing about a run by the clock, one not over, or one on file", async () => {
    const ask = stand({ runs: [run(1, { event: "schedule" }), run(2, { status: "in_progress" }), run(3, { created_at: "2026-12-20T00:00:00Z" })] });
    expect((await collect(ask, undefined, NOW)).attempts).toEqual([]);
    const first = await collect(stand({ runs: [run(900)], issues: [issue(1, "lost-events")] }), undefined, NOW);
    const again = stand({ runs: [run(900)], issues: [issue(1, "lost-events")] });
    expect(await collect(again, first, NOW)).toEqual(first);
    expect(again.asked.filter((path) => /jobs|timeline|contents/.test(path))).toEqual([]);
  });

  it("is red when GitHub lists fewer issues than are on file, or answers with something else", async () => {
    const first = await collect(stand({ issues: [issue(1, "lost-events"), issue(2, "lost-events")] }), undefined, NOW);
    await expect(collect(stand({ issues: [issue(2, "lost-events")] }), first, NOW)).rejects.toThrow("fewer issues than last time: 1");
    await expect(collect(stand({ issues: [issue(1, "made-up")] }), undefined, NOW)).rejects.toThrow("expected form");
    await expect(collect(stand({ issues: [issue(1, "lost-events", { created_at: "yesterday" })] }), undefined, NOW)).rejects.toThrow("time");
  });

  it("says whether a person started the watcher's run that opened an issue", async () => {
    const watch = [{ id: 5, event: "workflow_dispatch", run_started_at: "2026-12-26T00:59:00Z", updated_at: "2026-12-26T01:01:00Z" }];
    const file = await collect(stand({ issues: [issue(1, "lost-events")], watch }), undefined, NOW);
    expect(file.issues[0].opener).toEqual({ url: `${HOME}/actions/runs/5`, byHand: true });
  });

  it("refuses a number without a link", () => {
    for (const url of [undefined, "", "https://example.com/issues/1", `${HOME}/issues/`]) expect(() => checked([{ url, issue: null }]), `${url}`).toThrow("without a link");
  });

  it("knows every kind that the watcher writes, and no other", () => {
    const watch = readFileSync(new URL("../../.github/scripts/watch.py", import.meta.url), "utf8");
    const kinds = [...watch.split("\nKINDS = {\n")[1].split("\n}\n")[0].matchAll(/^    "([a-z-]+)": \(/gm)].map((hit) => hit[1]);
    expect(Object.keys(ROWS).toSorted()).toEqual(kinds.toSorted());
  });

  it("has on file exactly what follows from what is on file", () => {
    const file = JSON.parse(readFileSync(new URL("../evidence/repairs.json", import.meta.url), "utf8"));
    expect(file.entries).toEqual(repairs(file.issues, file.attempts));
  });
});

it("sends the token only with questions about runs and files", () => {
  for (const path of ["/actions/runs/1/attempts/1/jobs?per_page=100", "/contents/live-aws/live-aws.json?ref=abc"]) {
    expect(keyFor(path, "t")).toEqual({ authorization: "Bearer t" });
    expect(keyFor(path, undefined)).toEqual({});
    expect(keyFor(path, "")).toEqual({});
  }
  for (const path of ["/issues?state=all", "/issues/1/timeline", "/issues/actions/", "/actionsx/1"]) expect(keyFor(path, "t")).toEqual({});
});
