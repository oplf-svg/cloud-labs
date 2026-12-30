import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { APP_ID, byPerson, checked, collect, jobLog, keyFor, repairs, ROWS } from "./import-repairs.mjs";
import { Patience } from "./patient.mjs";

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
    if (/^\/actions\/runs\/\d+\/jobs\?filter=all/.test(path)) return { total_count: 0, jobs: [] };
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

/**
 * One lost event, asked for again on 26 December and counted on 27 December. Each option changes one part of the evidence.
 */
function lost({ missing = ["41"], asked = ["41"], extra = [], resend = "success", count = "lost: runs at GitHub 300, stored 300, missing 0", later = true, red = [], countStarted = "2026-12-27T15:00:00Z", countJob = "success", more = {}, attempt = 1, updated = "2026-12-26T10:00:00Z", waived = [], since = "2026-12-17T00:00:00Z", again, workflow = "live-aws", timeline, unreadable = false, second } = {}) {
  const look = (id, started, conclusion) => ({ id, name: "look", run_attempt: 1, conclusion, status: "completed", started_at: started, completed_at: started.replace(":00:00Z", ":05:00Z"), steps: [{}] });
  const resent = (id, started, conclusion) => ({ id, name: "resend", run_attempt: 1, conclusion, status: "completed", started_at: started, completed_at: started.replace(":00:00Z", ":07:00Z"), steps: [{}] });
  const said = (numbers) => [`Stopped. Events were lost. Finished runs of GitHub's that are not in the store: ${numbers.join(", ")}.`, ...red];
  const asking = (numbers) => [...numbers.map((one) => `resend: asking GitHub to send the delivery of run ${one}, attempt 1, again.`), ...extra, `resend: GitHub took ${numbers.length} requests.`];
  const jobs = { 900: [look(1, "2026-12-26T15:00:00Z", "failure"), resent(2, "2026-12-26T15:00:00Z", resend)], 901: [look(3, countStarted, countJob)] };
  const logs = { 1: said(missing), 2: asking(asked), 3: [count] };
  if (again) {
    jobs[900].unshift({ ...look(6, "2026-12-26T18:00:00Z", "failure"), run_attempt: 2 });
    logs[6] = said(again);
  }
  if (second) {
    jobs[902] = [look(4, "2026-12-27T01:00:00Z", "failure"), resent(5, "2026-12-27T01:00:00Z", "success")];
    logs[4] = said(second.missing);
    logs[5] = asking(second.asked);
  }
  const ask = stand({
    issues: [issue(1, "lost-events", { closed_at: "2026-12-27T20:47:00Z", updated_at: "2026-12-27T20:47:00Z", body: `<!-- watch lost-events|${workflow}|look|0 since 2026-12-26T15:00:00Z said 2026-12-26 -->\nWords.\n\n${second ? `- ${HOME}/actions/runs/902\n` : ""}- ${HOME}/actions/runs/900\n`, ...more })],
    timelines: timeline ? { 1: timeline } : {},
  });
  const full = async (path) => {
    const of = /^\/actions\/runs\/(\d+)\/jobs\?filter=all/.exec(path);
    if (of) return { total_count: jobs[of[1]].length, jobs: jobs[of[1]] };
    if (path.startsWith(`/actions/workflows/${workflow}.yml/runs?branch=main&event=schedule`)) return { workflow_runs: path.endsWith("page=1") && later ? [{ id: 901, created_at: "2026-12-27T14:59:00Z" }] : [] };
    const one = /^\/actions\/runs\/(\d+)$/.exec(path);
    if (one) return { id: Number(one[1]), status: "completed", run_attempt: attempt, created_at: "2026-12-26T09:00:00Z", updated_at: updated };
    if (path === "/contents/bootstrap/accepted-losses.json") return { content: Buffer.from(JSON.stringify({ aws: { since, accepted: waived.map((run) => ({ run })) }, azure: { since, accepted: [] }, gcp: { since, accepted: [] } })).toString("base64") };
    return ask(path);
  };
  const log = async (id) => (unreadable ? null : logs[id].map((line) => `2026-12-26T15:00:01.1234567Z ${line}`).join("\n"));
  return { ask: full, log };
}

const lostBy = async (options) => {
  const { ask, log } = lost(options);
  return (await collect(ask, undefined, NOW, log)).entries.map(({ by }) => by);
};

describe("a lost event that the software asked for again", () => {
  it("is repaired by itself when a later count found nothing missing", async () => {
    const { ask, log } = lost();
    const file = await collect(ask, undefined, NOW, log);
    expect(file.entries).toMatchObject([{ row: "lost", by: "alone", closed: "2026-12-27T15:05:00Z", url: `${HOME}/issues/1` }]);
    expect(file.issues[0].resent).toEqual({ resend: `${HOME}/actions/runs/900`, count: `${HOME}/actions/runs/901`, at: "2026-12-27T15:05:00Z" });
    expect(repairs(file.issues, file.attempts)).toEqual(file.entries);
  });

  it("is not, on a request alone", async () => {
    expect(await lostBy({ later: false })).toEqual(["not"]);
    expect(await lostBy({ count: "once: nothing." })).toEqual(["not"]);
    expect(await lostBy({ count: "lost: runs at GitHub 300, stored 299, missing 1" })).toEqual(["not"]);
    expect(await lostBy({ countJob: "failure" })).toEqual(["not"]);
    expect(await lostBy({ countStarted: "2026-12-27T21:00:00Z" })).toEqual(["not"]);
  });

  it("is not unless every missing run was asked for", async () => {
    expect(await lostBy({ missing: ["41", "42", "43", "44"], asked: ["41", "42", "43"], extra: ["resend: GitHub took 3 requests. 1 more are not asked for now."] })).toEqual(["not"]);
    expect(await lostBy({ missing: ["41", "42"], extra: ["resend: run 42, attempt 1: not asked. Words."] })).toEqual(["not"]);
    expect(await lostBy({ resend: "failure" })).toEqual(["not"]);
    expect(await lostBy({ resend: "skipped" })).toEqual(["not"]);
  });

  it("is not when a run was still missing after it had been asked for, so something else brought it", async () => {
    expect(await lostBy({ second: { missing: ["41", "44"], asked: ["44"] } })).toEqual(["not"]);
  });

  it("counts two mornings of requests when the second asked only for what was not asked before", async () => {
    expect(await lostBy({ second: { missing: ["44"], asked: ["44"] } })).toEqual(["alone"]);
  });

  it("is not when the count does not show that run as stored", async () => {
    expect(await lostBy({ count: "lost: runs at GitHub 300, stored 299, missing 0, accepted 1" })).toEqual(["not"]);
    expect(await lostBy({ waived: [41] })).toEqual(["not"]);
    expect(await lostBy({ attempt: 2 })).toEqual(["not"]);
    expect(await lostBy({ updated: "2026-12-27T14:30:00Z" })).toEqual(["not"]);
    expect(await lostBy({ red: ["Stopped. Whether events were lost could not be checked: GitHub named no run at all."] })).toEqual(["not"]);
  });

  it("is not when the count no longer looks at runs made so early", async () => {
    expect(await lostBy({ since: "2026-12-27T00:00:00Z" })).toEqual(["not"]);
  });

  it("is not when a later attempt of the run still missed what had been asked for", async () => {
    expect(await lostBy({ again: ["41"] })).toEqual(["not"]);
  });

  it("is not when a person started a morning's run again, or the run that counted", async () => {
    const changed = (run, more) => {
      const { ask, log } = lost();
      return collect(async (path) => {
        const answer = await ask(path);
        if (!path.startsWith(`/actions/runs/${run}/jobs?filter=all`)) return answer;
        const jobs = more(answer.jobs);
        return { total_count: jobs.length, jobs };
      }, undefined, NOW, async (id) => (id === 8 ? log(1) : log(id === 9 ? 3 : id)));
    };
    // The count was red first, with the event still missing, and green only on a second try.
    const second = await changed(901, ([look]) => [{ ...look, id: 8, conclusion: "failure" }, { ...look, id: 9, run_attempt: 2 }]);
    expect(second.entries).toMatchObject([{ by: "not" }]);
    // The red morning itself was started again, and was green then: somebody was at it.
    const morning = await changed(900, (jobs) => [...jobs, { ...jobs[0], id: 9, run_attempt: 2, conclusion: "success" }]);
    expect(morning.entries).toMatchObject([{ by: "not" }]);
  });

  it("is not on Azure when the job beside the database had failed on a red morning, since it may miss more than is named", async () => {
    expect(await lostBy({ workflow: "live", red: ["Stopped. Whether events were lost could not be checked, or some were: the newest run of the job job-live-lost says Failed. Its log in Azure says which."] })).toEqual(["not"]);
  });

  it("on Azure needs the job beside the database, when the list does not show every run", async () => {
    const seen = "lost: runs at GitHub 335, stored 40, missing 0, not seen 295";
    const job = (when, how = "Succeeded") => `lost: the job job-live-lost looked at ${when} UTC: ${how}. Its numbers are in its log in Azure.`;
    const azure = (lines) => {
      const { ask, log } = lost({ workflow: "live", count: seen });
      return collect(ask, undefined, NOW, async (id) => (await log(id)) + (id === 3 ? lines.map((line) => `\n2026-12-27T15:00:02Z ${line}`).join("") : ""));
    };
    expect((await azure([])).entries).toMatchObject([{ by: "not" }]);
    expect((await azure([job("2026-12-26 07:12")])).entries).toMatchObject([{ by: "not" }]);
    expect((await azure([job("2026-12-27 07:12", "Failed")])).entries).toMatchObject([{ by: "not" }]);
    expect((await azure([job("2026-12-27 07:12")])).entries).toMatchObject([{ by: "alone" }]);
  });

  it("is not when a person did something on its issue, or ten red runs may not be all", async () => {
    expect(await lostBy({ timeline: [{ event: "commented", user: PERSON }] })).toEqual(["not"]);
    expect(await lostBy({ more: { body: `<!-- watch lost-events|live-aws|look|0 since 2026-12-26T15:00:00Z said 2026-12-26 -->\nWords.\n\n${`- ${HOME}/actions/runs/900\n`.repeat(1)}${[...Array(9).keys()].map((n) => `- ${HOME}/actions/runs/${800 + n}\n`).join("")}` } })).toEqual(["not"]);
    expect(await lostBy({ more: { state: "open", closed_at: null } })).toEqual(["open"]);
  });

  it("asks again next time about logs that could not be read, and never about what was read", async () => {
    const none = lost({ unreadable: true });
    const first = await collect(none.ask, undefined, NOW, none.log);
    expect(first.entries).toMatchObject([{ by: "not" }]);
    expect("resent" in first.issues[0]).toBe(false);
    const good = lost();
    const second = await collect(good.ask, first, NOW, good.log);
    expect(second.entries).toMatchObject([{ by: "alone" }]);
    // The logs are gone after 90 days: what was read stays.
    const gone = lost({ unreadable: true, more: { updated_at: "2027-04-01T00:00:00Z" } });
    expect((await collect(gone.ask, second, NOW, gone.log)).entries).toEqual(second.entries);
  });

  it("reads the sentences that the scripts print", () => {
    const script = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
    const lostPy = script("bootstrap/scripts/lost.py");
    for (const part of ["lost: runs at GitHub ", ", missing ", ", not seen ", ", accepted ", "Events were lost. Finished runs of GitHub's that are not in the store: ", "Whether events were lost could not be checked"]) expect(lostPy, part).toContain(part);
    expect(script("bootstrap/scripts/resend.py")).toContain('f"resend: asking GitHub to send the delivery of run {run}, attempt {attempt}, again."');
    expect(script("live/deploy/once.py")).toContain('f"lost: the job {LOST_JOB} looked at {said(when)}: {status}.');
  });
});

describe("a job's log", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("is fetched from where GitHub points to, without the token", async () => {
    const asked = [];
    vi.stubGlobal("fetch", async (url, options) => {
      asked.push([url, options.headers?.authorization]);
      return url.startsWith("https://api.github.com") ? new Response(null, { status: 302, headers: { location: "https://logs.example/1" } }) : new Response("words");
    });
    expect(await jobLog(7, "t")).toBe("words");
    expect(asked).toEqual([["https://api.github.com/repos/oplf-svg/cloud-labs/actions/jobs/7/logs", "Bearer t"], ["https://logs.example/1", undefined]]);
  });

  it("is not known without a token, or when it is refused or gone", async () => {
    expect(await jobLog(7, undefined)).toBe(null);
    for (const status of [403, 404, 410]) {
      vi.stubGlobal("fetch", async () => new Response(null, { status }));
      expect(await jobLog(7, "t")).toBe(null);
    }
    vi.stubGlobal("fetch", async () => new Response(null, { status: 500 }));
    const patience = new Patience({ rest: async () => {} });
    await expect(jobLog(7, "t", patience)).rejects.toThrow("500");
  });
});
