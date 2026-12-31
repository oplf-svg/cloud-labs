import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import RUNS from "../fixtures/github/runs-2026-12-01.json";
import HOSTILE from "../fixtures/github/runs-hostile.json";
import FLOWS from "../fixtures/github/workflows-2026-12-01.json";
import { EXPECTED } from "../src/live/clock.ts";
import COPY from "../src/live/copy.json";
import { API, PAGE, cronTimes, filterRuns, filterWorkflows, isFull, matchDays, runUrl, type Run } from "../src/live/feed.ts";
import { change, fold, stamp, view, type Answer, type SlotRow } from "../src/live/view.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";
import { copy } from "../../scripts/import-live.mjs";

const ROOT = new URL("../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");
const KEYS = ["attempt", "created", "event", "id", "result", "started", "updated", "workflow"];
const AT = "2026-12-01T15:30:34Z";
const run = (over: Partial<Run>): Run => ({ id: "1", workflow: "nightly-destroy", event: "schedule", result: "success", attempt: 1, created: AT, started: AT, updated: AT, ...over });

describe("what the page takes from GitHub", () => {
  it("takes every run of a recorded answer, and only the fields that it knows", () => {
    const runs = filterRuns(RUNS);
    expect(runs).toHaveLength(66);
    for (const one of runs) {
      expect(Object.keys(one).toSorted()).toEqual(KEYS);
      expect(one.id).toMatch(/^\d+$/);
      expect(one.workflow).not.toBe("unknown");
      expect(one.event).not.toBe("unknown");
    }
    expect(runs.map((one) => one.created)).toEqual(runs.map((one) => one.created).toSorted().toReversed());
    expect(runs.filter((one) => one.event === "schedule")).toHaveLength(16);
  });

  it("lets nothing else through from a hostile answer", () => {
    const runs = filterRuns(HOSTILE);
    // 9 has a day without a time; 10 began at a time in another form, which is left out; 11 is of 31 February, 12 at 24:00.
    expect(runs.map((one) => one.id)).toEqual(["1", "10", "5", "6", "8"]);
    const [first, tenth, fifth, sixth, eighth] = runs;
    expect(tenth!.started).toBeNull();
    expect(first).toMatchObject({ workflow: "unknown", event: "unknown", result: "unknown" });
    expect(fifth).toMatchObject({ workflow: "site", result: "running", attempt: 1, started: null });
    expect(sixth).toMatchObject({ workflow: "nightly-destroy", result: "failure", attempt: 2 });
    expect(eighth).toMatchObject({ workflow: "cost", event: "unknown", result: "unknown" });
    const all = JSON.stringify(runs);
    for (const bad of ["<", "evil", "javascript", "secret", "phish"]) expect(all).not.toContain(bad);
    for (const one of runs) expect(runUrl(one)).toBe(`https://github.com/oplf-svg/cloud-labs/actions/runs/${one.id}`);
    expect(runUrl({ id: "1/../../x" })).toBe("https://github.com/oplf-svg/cloud-labs/actions");
    for (const nothing of [null, {}, { workflow_runs: "x" }, "x"]) expect(() => filterRuns(nothing)).toThrow();
    const on = (created: string) => filterRuns({ workflow_runs: [{ id: 1, path: ".github/workflows/site.yml", event: "push", status: "completed", conclusion: "success", created_at: created, updated_at: created }] }).length;
    expect(["2026-02-28T09:00:00Z", "2028-02-29T09:00:00Z", "2026-12-31T23:59:59Z"].map(on)).toEqual([1, 1, 1]);
    expect(["2026-02-29T09:00:00Z", "2026-02-31T09:00:00Z", "2026-04-31T09:00:00Z", "2026-11-30T24:00:00Z", "2026-11-30T23:60:00Z", "2026-13-01T00:00:00Z"].map(on)).toEqual([0, 0, 0, 0, 0, 0]);
  });

  it("knows whether each workflow is on", () => {
    expect(filterWorkflows(FLOWS)).toEqual({ ci: "active", cost: "active", "nightly-destroy": "active", "sign-in": "active", site: "active" });
    const odd = { workflows: [{ path: ".github/workflows/site.yml", state: "disabled_inactivity" }, { path: ".github/workflows/x.yml", state: "active" }, { path: ".github/workflows/ci.yml", state: "<b>" }] };
    expect(filterWorkflows(odd)).toEqual({ site: "disabled_inactivity", ci: "unknown" });
    expect(() => filterWorkflows({})).toThrow();
  });

  it("asks GitHub's public address for cloud-labs, and nothing else", () => {
    expect(API).toBe("https://api.github.com/repos/oplf-svg/cloud-labs/actions");
  });
});

describe("the clock's times", () => {
  it("are read from the workflow files, and the page names no others", () => {
    expect(cronTimes(read(".github/workflows/nightly-destroy.yml"))).toEqual(["02:17", "04:17"]);
    expect(cronTimes(read(".github/workflows/site.yml"))).toEqual(["06:41"]);
    expect(EXPECTED).toEqual([{ workflow: "nightly-destroy", times: ["02:17", "04:17"] }, { workflow: "site", times: ["06:41"] }]);
  });

  it.each(['    - cron: "*/5 * * * *"', '    - cron: "17 2 * * 1"', '    - cron: "17 2 1 * *"', '    - cron: "61 2 * * *"', "on: push"])("stop the build at a schedule that the page cannot read: %s", (line) => {
    expect(() => cronTimes(`on:\n  schedule:\n${line}\n`)).toThrow();
  });
});

describe("the times next to the runs", () => {
  const recorded = filterRuns(RUNS);
  const days = matchDays(EXPECTED, recorded, AT);
  const slot = (date: string, due: string) => days.find((one) => one.date === date)!.slots.find((one) => one.due === `${date}T${due}:00Z`)!;

  it("match the scheduled runs in order, each time to the first run after it that no earlier time took", () => {
    expect(days.map((one) => one.date)).toEqual(["2026-12-01", "2026-11-30", "2026-11-29", "2026-11-28", "2026-11-27", "2026-11-26", "2026-11-25"]);
    expect(slot("2026-11-30", "02:17")).toMatchObject({ state: "started", late: 9 * 60 + 12, run: { id: "46409842121" } });
    expect(slot("2026-11-30", "04:17")).toMatchObject({ state: "started", late: 11 * 60 + 18, run: { id: "46451992301" } });
    expect(slot("2026-11-30", "06:41")).toMatchObject({ state: "started", late: 13 * 60, run: { id: "46497946362" } });
    expect(slot("2026-11-25", "06:41")).toMatchObject({ state: "started", late: 10 * 60 + 54, run: { id: "45666409089" } });
  });

  it("say not started only after the day and 24 hours more, and not started yet before", () => {
    expect(slot("2026-11-25", "02:17").state).toBe("not-started");
    expect(days[0]!.slots.map((one) => [one.due.slice(11, 16), one.state])).toEqual([["02:17", "not-yet"], ["04:17", "not-yet"], ["06:41", "not-yet"]]);
    const night = [{ workflow: "nightly-destroy" as const, times: ["02:17"] }];
    const at = (now: string) => matchDays(night, [], now, false, 3).find((one) => one.date === "2026-11-29")!.slots[0]!.state;
    expect(at("2026-11-30T23:59:59Z")).toBe("not-yet");
    expect(at("2026-12-01T00:00:00Z")).toBe("not-started");
  });

  it("cross a month: a run of 1 December belongs to a time of 30 November", () => {
    const night = [{ workflow: "nightly-destroy" as const, times: ["04:17"] }];
    const late = run({ id: "9", created: "2026-12-01T00:10:00Z" });
    const [first, second] = matchDays(night, [late], "2026-12-01T00:30:00Z", false, 2);
    expect(first!.slots).toEqual([]);
    expect(second!.slots[0]).toMatchObject({ due: "2026-11-30T04:17:00Z", state: "started", late: 19 * 60 + 53 });
  });

  it("take no run twice, no run of another workflow, none that was not started by the clock, and none a day late", () => {
    const night = [{ workflow: "nightly-destroy" as const, times: ["02:17", "04:17"] }];
    const runs = [run({ id: "1", created: "2026-11-30T05:00:00Z" }), run({ id: "2", workflow: "site", created: "2026-11-30T06:00:00Z" }), run({ id: "3", event: "workflow_dispatch", created: "2026-11-30T07:00:00Z" })];
    const [, day] = matchDays(night, runs, "2026-12-01T12:00:00Z", false, 2);
    expect(day!.slots.map((one) => [one.state, one.run?.id])).toEqual([["started", "1"], ["not-yet", undefined]]);
    // A run 24 hours after a time belongs to the same time of the next day.
    const next = run({ id: "4", created: "2026-12-01T02:17:00Z" });
    const [, , first, second] = matchDays([{ workflow: "nightly-destroy", times: ["02:17"] }], [next], "2026-12-03T00:00:00Z", false, 4);
    expect([first!.date, first!.slots[0]!.state, first!.slots[0]!.late]).toEqual(["2026-12-01", "started", 0]);
    expect([second!.date, second!.slots[0]!.state]).toEqual(["2026-11-30", "not-started"]);
  });

  it("leave a start that GitHub dropped free, and move no run after it", () => {
    const night = [{ workflow: "nightly-destroy" as const, times: ["02:17", "04:17"] }];
    const onTime = ["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28"].flatMap((day, i) => [`${day}T02:20:00Z`, ...(day === "2026-11-26" ? [] : [`${day}T04:20:00Z`])].map((created, j) => run({ id: `${i}${j}`, created })));
    const days = matchDays(night, onTime, "2026-11-30T12:00:00Z", false, 6);
    const states = days.flatMap((one) => one.slots.map((slot) => `${slot.due.slice(5, 16)} ${slot.state}${slot.late === undefined ? "" : ` ${slot.late}`}`));
    expect(states).toEqual(["11-30T02:17 not-yet", "11-30T04:17 not-yet", "11-29T02:17 not-yet", "11-29T04:17 not-yet", "11-28T02:17 started 3", "11-28T04:17 started 3", "11-27T02:17 started 3", "11-27T04:17 started 3", "11-26T02:17 started 3", "11-26T04:17 not-started", "11-25T02:17 started 3", "11-25T04:17 started 3"]);
  });

  it("give no run to a time more than two days before it", () => {
    const night = [{ workflow: "nightly-destroy" as const, times: ["02:17"] }];
    const runs = [run({ id: "2", created: "2026-11-26T02:20:00Z" }), run({ id: "3", created: "2026-11-27T02:20:00Z" }), run({ id: "4", created: "2026-11-28T01:00:00Z" })];
    const states = matchDays(night, runs, "2026-11-30T12:00:00Z", false, 6).map((one) => `${one.date} ${one.slots[0]!.state} ${one.slots[0]!.run?.id ?? ""}`);
    expect(states.slice(2)).toEqual(["2026-11-28 not-started ", "2026-11-27 started 3", "2026-11-26 started 2", "2026-11-25 not-started "]);
  });

  it("count days in UTC, wherever the browser is", () => {
    const before = process.env.TZ;
    try {
      for (const zone of ["Pacific/Auckland", "America/Los_Angeles"]) {
        process.env.TZ = zone;
        expect(matchDays(EXPECTED, filterRuns(RUNS), AT).map((one) => one.date), zone).toEqual(days.map((one) => one.date));
        expect(matchDays(EXPECTED, filterRuns(RUNS), AT)[1]!.slots.map((one) => one.state), zone).toEqual(["started", "started", "started"]);
      }
    } finally {
      if (before === undefined) delete process.env.TZ;
      else process.env.TZ = before;
    }
  });

  it("judge no time before the oldest run of a full answer", () => {
    const many = Array.from({ length: PAGE }, (_, i) => run({ id: String(i + 1), event: "push", created: new Date(Date.parse("2026-11-29T00:00:00Z") + i * 60000).toISOString().replace(".000Z", "Z") }));
    const seen = matchDays(EXPECTED, many, AT, true);
    expect(matchDays(EXPECTED, many, AT, false).find((one) => one.date === "2026-11-28")!.slots.every((one) => one.state === "not-started")).toBe(true);
    expect(seen.find((one) => one.date === "2026-11-28")!.slots.every((one) => one.state === "outside")).toBe(true);
    expect(seen.find((one) => one.date === "2026-11-29")!.slots.map((one) => one.state)).toEqual(["not-started", "not-started", "not-started"]);
  });

  // A receiver holds only the runs that came after its webhook was added, and while its cloud was on: on 3 December 2026 its
  // first was a run of ci at 14:56, while the clock's nights before it did run.
  it("never say not started for a time before the oldest run that a receiver holds, full or not", () => {
    const now = "2026-12-03T17:05:00Z";
    const first = run({ id: "47132467901", workflow: "ci", event: "pull_request", created: "2026-12-03T14:56:00Z" });
    const days = matchDays(EXPECTED, [first], now, false, 7, true);
    const before = days.flatMap((one) => one.slots).filter((slot) => slot.due < first.created);
    expect(before.length).toBeGreaterThan(10);
    expect(new Set(before.map((slot) => slot.state))).toEqual(new Set(["unheard"]));
    // The same runs from GitHub, which holds all of them: there those times were not started.
    expect(matchDays(EXPECTED, [first], now, false, 7).flatMap((one) => one.slots).some((slot) => slot.state === "not-started")).toBe(true);
    // With no run at all, a receiver knows no time.
    expect(new Set(matchDays(EXPECTED, [], now, false, 7, true).flatMap((one) => one.slots.map((slot) => slot.state)))).toEqual(new Set(["unheard"]));
  });

  it("let the oldest run that a receiver holds still take its own time, and judge the times after it", () => {
    const night = [{ workflow: "nightly-destroy" as const, times: ["02:17"] }];
    const late = run({ id: "7", created: "2026-11-29T03:00:00Z" });
    const days = matchDays(night, [late], "2026-12-02T12:00:00Z", false, 5, true).map((one) => `${one.date} ${one.slots[0]!.state}`);
    expect(days).toEqual(["2026-12-02 not-yet", "2026-12-01 not-yet", "2026-11-30 not-started", "2026-11-29 started", "2026-11-28 unheard"]);
  });
});

describe("what the page says", () => {
  const answer: Answer = { asked: AT, runs: filterRuns(RUNS), states: filterWorkflows(FLOWS), full: false };

  it.each(LANGS)("says the same in each language for the same answer (%s)", (lang) => {
    const words = WORDS[lang];
    const shown = view(answer, EXPECTED, lang, words);
    expect(shown.rows).toHaveLength(30);
    expect(shown.off).toEqual([]);
    expect(shown.full).toBe(false);
    expect(shown.days[1]!.slots[2]!.what).toBe(`${words.live.slots.started(words.live.late(13 * 60))}, ${words.live.results.success}`);
    expect(shown.rows[0]!.url).toBe("https://github.com/oplf-svg/cloud-labs/actions/runs/46497946362");
  });

  it.each(LANGS)("says under a receiver's answer from when it knows, and not that GitHub's answer was full (%s)", (lang) => {
    const words = WORDS[lang];
    const runs = [run({ id: "2", created: "2026-12-01T15:10:00Z", event: "push" })];
    const shown = view({ asked: AT, runs, states: {}, full: true, heard: true }, EXPECTED, lang, words);
    expect(shown.since).toBe(words.live.since(stamp(lang, "2026-12-01T15:10:00Z", words)));
    expect(shown.full).toBe(false);
    expect(shown.days.flatMap((one) => one.slots).filter((slot) => slot.kind === "unheard").every((slot) => slot.what === words.live.slots.unheard)).toBe(true);
    expect(view({ asked: AT, runs: [], states: {}, full: false, heard: true }, EXPECTED, lang, words).since).toBe(words.live.since(null));
    expect(view({ asked: AT, runs, states: {}, full: false }, EXPECTED, lang, words).since).toBeNull();
  });

  it("knows the live feed's own two workflows by the names in their files", () => {
    for (const name of ["live", "live-aws"]) {
      expect(read(`.github/workflows/${name}.yml`).split("\n")[0]).toBe(`name: ${name}`);
      const [shown] = filterRuns({ workflow_runs: [{ id: 5, path: `.github/workflows/${name}.yml`, event: "push", status: "completed", conclusion: "success", created_at: AT, updated_at: AT }] });
      expect(view({ asked: AT, runs: [shown!], states: {}, full: false }, EXPECTED, "en", WORDS.en).rows[0]!.workflow).toBe(name);
    }
  });

  it("says that a deploy started probe, and that a person started any other run by hand", () => {
    const run = { id: "7", event: "workflow_dispatch", result: "success", attempt: 1, created: "2026-12-01T06:00:00Z", started: "2026-12-01T06:00:00Z", updated: "2026-12-01T06:00:10Z" } as const;
    const runs = [{ ...run, workflow: "probe" }, { ...run, id: "8", workflow: "live-aws" }] as const;
    const how = (lang: "en" | "es" | "fr") => view({ asked: "2026-12-01T07:00:00Z", runs: runs.map((one) => ({ ...one })), states: {}, full: false }, [], lang, WORDS[lang]).rows.map((row) => row.how);
    expect(how("en")).toEqual(["a deploy", "a person"]);
    expect(how("es")).toEqual(["un despliegue", "una persona"]);
    expect(how("fr")).toEqual(["un déploiement", "une personne"]);
  });

  it("names a run that was tried twice, and a workflow that is off", () => {
    const words = WORDS.en;
    const shown = view({ asked: AT, runs: [run({ id: "6", attempt: 2, result: "failure" })], states: { "nightly-destroy": "disabled_inactivity", site: "active" }, full: false }, EXPECTED, "en", words);
    expect(shown.rows[0]).toMatchObject({ result: "red, attempt 2", how: "GitHub's scheduler", workflow: "nightly-destroy" });
    expect(shown.off).toEqual(["nightly-destroy is switched off by GitHub after 60 days without a change."]);
    expect(view({ asked: AT, runs: [], states: {}, full: false }, EXPECTED, "en", words).off).toEqual(["nightly-destroy is in a state that the page does not know.", "site is in a state that the page does not know."]);
  });

  it("says it aloud only when the first run of GitHub's list is new or has another colour", () => {
    const words = WORDS.en;
    const a = { asked: AT, runs: [run({ id: "1", result: "running", workflow: "site" })], states: {}, full: false };
    expect(change(a, a, words)).toBeNull();
    expect(change(a, { ...a, runs: [run({ id: "1", result: "failure", workflow: "site" })] }, words)).toBe("Change: the run of site is red.");
    expect(change(a, { ...a, runs: [run({ id: "2", result: "running" })] }, words)).toBe("Change: the run of nightly-destroy is running.");
  });

  it.each([
    ["en", "A copy of GitHub's answer from December 1, 2026, 15:30 UTC, kept with the site.", "3 h 12 min later"],
    ["es", "Una copia de la respuesta de GitHub del 1 de diciembre de 2026, 15:30 UTC, guardada con el sitio.", "3 h 12 min después"],
    ["fr", "Une copie de la réponse de GitHub du 1er décembre 2026, 15:30 UTC, gardée avec le site.", "3 h 12 min plus tard"],
  ] as const)("writes times as each language does (%s)", (lang, said, late) => {
    const words = WORDS[lang];
    expect(words.live.copy(stamp(lang, AT, words))).toBe(said);
    expect(words.live.late(192)).toBe(late);
  });
});

describe("the copy kept with the site", () => {
  it("holds only what the filter lets through, and says when it was asked", () => {
    const kept = COPY as Answer;
    expect(kept.asked).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
    expect(Object.keys(kept).toSorted()).toEqual(["asked", "full", "runs", "states"]);
    // Full when GitHub gave a whole page: then the page says that older runs are not in it.
    expect(kept.full).toBe(kept.runs.length >= PAGE);
    for (const one of kept.runs) expect(Object.keys(one).toSorted()).toEqual(KEYS);
    expect(filterRuns({ workflow_runs: kept.runs.map((one) => ({ id: Number(one.id), path: `.github/workflows/${one.workflow}.yml`, event: one.event, status: one.result === "running" ? "in_progress" : "completed", conclusion: one.result, run_attempt: one.attempt, created_at: one.created, run_started_at: one.started, updated_at: one.updated })) })).toEqual(kept.runs);
    expect(() => copy(RUNS, FLOWS, "now")).toThrow();
    expect(copy(RUNS, FLOWS, AT)).toEqual({ asked: AT, runs: filterRuns(RUNS), states: filterWorkflows(FLOWS), full: false });
    // Full is counted before the filter leaves anything out.
    const hundred = { workflow_runs: [...Array.from({ length: 99 }, (_, i) => RUNS.workflow_runs[i % 66]), { id: "not a number" }] };
    expect(isFull(hundred)).toBe(true);
    expect(filterRuns(hundred).length).toBeLessThan(100);
  });
});

describe("the page's rules for the browser", () => {
  it("lets the browser ask GitHub's API and nothing else that it did not before", () => {
    const config = read("site/pages/astro.config.mjs");
    expect(config).toContain(`directives: ["default-src 'none'", "img-src 'self' data:", "font-src 'self'", \`connect-src 'self' https://api.github.com \${RECEIVERS.azure} \${RECEIVERS.aws} \${RECEIVERS.gcp}\${DOOR_TOO}\`, "base-uri 'none'", "form-action 'none'"]`);
  });

  it("sets what GitHub sends as text, never as HTML", () => {
    const script = read("site/pages/src/live/client.ts");
    expect(script).not.toMatch(/innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function/);
    expect(script).toContain('credentials: "omit"');
  });
});

describe("the rows of times that no answer could know", () => {
  const row = (due: string, kind: SlotRow["kind"], workflow = "night.yml"): SlotRow => ({ workflow, due, what: kind, kind, url: null });

  it("fold into one line from the first time to the last, and only when they are next to each other", () => {
    const rows = fold([row("00:17", "unheard"), row("02:17", "unheard", "sign-in.yml"), row("04:17", "unheard"), row("06:41", "not-started"), row("08:17", "unheard"), row("09:17", "outside"), row("10:17", "outside")]);
    expect(rows.map((one) => [one.due, one.workflow, one.kind])).toEqual([
      ["00:17–04:17", "night.yml, sign-in.yml", "unheard"],
      ["06:41", "night.yml", "not-started"],
      ["08:17", "night.yml", "unheard"],
      ["09:17–10:17", "night.yml", "outside"],
    ]);
  });

  it("never fold a time that something happened at", () => {
    expect(fold([row("00:17", "not-started"), row("02:17", "not-started")])).toHaveLength(2);
  });
});
