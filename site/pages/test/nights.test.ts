import { describe, expect, it } from "vitest";
import { NIGHTS, NIGHT_TIMES } from "../src/pictures/lab.ts";
import { label, matched, nightsPlan, startTimes, type Nights, type NightWords } from "../src/pictures/nights.ts";
import { nights } from "../src/pictures/pictures.ts";
import { WORDS as ALL_WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const FILE = NIGHTS as Nights;
const run = (number: number, created: string, conclusion = "success", red: string[] = []) => ({ number, attempt: 1, created, conclusion, red });
const file = (runs: Nights["runs"], until = "2026-11-28T00:00:00Z"): Nights => ({ repo: "oplf-svg/cloud-labs", workflow: "nightly-destroy.yml", since: "2026-11-24T23:11:58Z", until, runs });
const WORDS: NightWords = { day: (iso) => iso.slice(0, 10), late: (m) => `${m}m`, ok: "ok", red: (n) => `red ${n}`, none: "none", notYet: "not yet", other: (c) => `[${c}]`, unknown: "?", axis: "hours" };

describe("B1 and B2, the nights by GitHub's clock", () => {
  it("takes the start times from the workflow, and has one for each of them on each day of the file", () => {
    expect(NIGHT_TIMES).toEqual(["02:17", "04:17"]);
    const starts = matched(NIGHT_TIMES, FILE);
    // From 25 November, the first day whose start times were all on main, to the file's last day.
    const days = (Date.parse(FILE.until) - Date.parse("2026-11-25")) / 86_400_000;
    expect(starts).toHaveLength(days * NIGHT_TIMES.length);
    expect(starts.map((one) => one.due)).toEqual(startTimes(NIGHT_TIMES, FILE.since, FILE.until));
  });

  it("gives every run of the file to exactly one start time, and how late it came", () => {
    const starts = matched(NIGHT_TIMES, FILE);
    expect(starts.flatMap((one) => (one.run ? [one.run.number] : [])).toSorted((a, b) => a - b)).toEqual(FILE.runs.map((one) => one.number).toSorted((a, b) => a - b));
    for (const one of starts) if (one.run) expect(one.late).toBe(Math.round((Date.parse(one.run.created) - Date.parse(one.due)) / 60_000));
    // The first that came: due on 26 November at 02:17, it came at 10:49:07.
    expect(starts.find((one) => one.due === "2026-11-26T02:17:00Z")).toMatchObject({ late: 512, known: true });
  });

  it("shows a start that never came as none, and does not make the next day's look late for it", () => {
    const starts = matched(["02:17", "04:17"], file([run(1, "2026-11-26T10:00:00Z"), run(2, "2026-11-27T09:00:00Z"), run(3, "2026-11-27T11:00:00Z")]));
    const at = (due: string) => starts.find((one) => one.due === due)!;
    expect(at("2026-11-25T02:17:00Z")).toMatchObject({ run: null, known: true });
    // One run on the 26th: which of its two start times it was, nobody knows.
    expect(at("2026-11-26T02:17:00Z")).toMatchObject({ late: 463, known: false });
    expect(at("2026-11-26T04:17:00Z")).toMatchObject({ run: null, known: false });
    expect(at("2026-11-27T02:17:00Z")).toMatchObject({ late: 403, known: true });
    expect(at("2026-11-27T04:17:00Z")).toMatchObject({ late: 403, known: true });
    expect(label(at("2026-11-26T04:17:00Z"), WORDS)).toBe("none (?)");
  });

  it("says a red run with how many jobs were red, and names them in the table", () => {
    const starts = matched(["02:17"], file([run(1, "2026-11-25T03:00:00Z", "failure", ["destroy-aws", "tell"])], "2026-11-26T00:00:00Z"));
    expect(label(starts[0]!, WORDS)).toBe("43m · red 2");
    const { rows } = nights("en", file([run(1, "2026-11-25T03:00:00Z", "failure", ["destroy-aws", "tell"]), run(2, "2026-11-25T05:00:00Z")], "2026-11-26T00:00:00Z"));
    expect(rows[0]).toEqual(["November 25, 2026", "02:17", "03:00", "0 h 43 min", "red, red: destroy-aws, tell"]);
    // In the page's own words in every language, as /live/ says them.
    expect(nights("es", file([run(1, "2026-11-25T03:00:00Z", "failure", ["tell"]), run(2, "2026-11-25T05:00:00Z")], "2026-11-26T00:00:00Z")).rows[0]![4]).toBe("roja, en rojo: tell");
    expect(nights("fr", file([run(1, "2026-11-25T03:00:00Z", "cancelled"), run(2, "2026-11-25T05:00:00Z")], "2026-11-26T00:00:00Z")).rows[0]![4]).toBe("annulée");
  });

  it("says none came only once the start's day is over and a day more, and none so far before", () => {
    const starts = matched(["02:17"], file([], "2026-11-28T00:00:00Z"));
    expect(starts.map((one) => [one.due.slice(0, 10), one.final, label(one, WORDS)])).toEqual([["2026-11-25", true, "none"], ["2026-11-26", true, "none"], ["2026-11-27", false, "not yet"]]);
  });

  it("does not claim to know whose a run is that the rules gave to an earlier day", () => {
    const starts = matched(["02:17", "04:17"], file([run(1, "2026-11-26T10:00:00Z"), run(2, "2026-11-27T01:00:00Z")]));
    const at = (due: string) => starts.find((one) => one.due === due)!;
    expect(at("2026-11-26T04:17:00Z")).toMatchObject({ run: { number: 2 }, known: false });
  });

  it("shows a run that has not ended by what it is doing, not as red", () => {
    const starts = matched(["02:17"], file([run(1, "2026-11-25T09:00:00Z", "in_progress")], "2026-11-26T00:00:00Z"));
    expect(label(starts[0]!, WORDS)).toBe("403m · [in_progress]");
    expect(nightsPlan(starts, WORDS).bars[0]!.kind).toBe("other");
    expect(nights("en", file([run(1, "2026-11-25T09:00:00Z", "in_progress"), run(2, "2026-11-25T09:30:00Z")], "2026-11-26T00:00:00Z")).rows[0]![4]).toBe("running");
  });

  it("stops at a run outside the file's days, or before any start time it could be for", () => {
    expect(() => matched(["02:17"], file([run(1, "2026-11-28T03:00:00Z")]))).toThrow("outside");
    expect(() => matched(["02:17"], file([run(1, "2026-11-25T01:00:00Z")]))).toThrow("before any start time");
  });

  it("draws bars from 0 on one axis, as long as the clock was late, with their words inside the picture", () => {
    for (const lang of LANGS) {
      const { plan, older, rows } = nights(lang);
      const bars = [...(older?.plan.bars ?? []), ...plan.bars];
      expect(plan.ticks[0]).toMatchObject({ x: plan.x0, label: "0" });
      expect(Number(plan.ticks.at(-1)!.label) % 4).toBe(0);
      const most = Math.max(...matched(NIGHT_TIMES, FILE).map((one) => one.late ?? 0)) / 60;
      expect(Number(plan.ticks.at(-1)!.label)).toBeGreaterThanOrEqual(most);
      expect(bars).toHaveLength(rows.length);
      for (const bar of bars) {
        expect(bar.w).toBeLessThanOrEqual(plan.plotWidth);
        expect(bar.labelX + bar.label.length * 7.0, `${lang} ${bar.label}`).toBeLessThanOrEqual(plan.width - 4);
        // After its bar, or under it: never on it.
        expect(bar.labelY > bar.y + 14 || bar.labelX >= plan.x0 + bar.w, `${lang} ${bar.label}`).toBe(true);
      }
      expect(bars.filter((bar) => bar.kind === "none").map((bar) => bar.due)).toEqual(["2026-11-25T02:17:00Z", "2026-11-25T04:17:00Z", "2026-12-02T02:17:00Z", "2026-12-03T04:17:00Z"]);
      // Whose run it was, where that is not known and does not fit after the rest: on a line of its own, under it.
      const more = bars.filter((bar) => bar.more);
      if (lang === "fr") expect(more.length).toBeGreaterThan(0);
      for (const bar of more) {
        expect(plan.x0 + bar.more!.label.length * 7.0, `${lang} ${bar.more!.label}`).toBeLessThanOrEqual(plan.width - 4);
        expect(bar.more!.y).toBeGreaterThan(bar.labelY);
        expect(bar.more!.label).toMatch(/^\(.+\)$/);
      }
    }
  });

  it("keeps the newest seven days in sight and the older ones for a fold, none lost or twice, on one axis", () => {
    // The first whole day is 25 November, so a file that ends n days after its start holds n days.
    const until = (n: number) => new Date(Date.parse("2026-11-25") + n * 86_400_000).toISOString().replace(".000Z", "Z");
    for (const n of [1, 7]) {
      const made = nights("en", file([], until(n)));
      expect(made.older, `${n}`).toBeNull();
      expect(made.plan.days, `${n}`).toHaveLength(n);
    }
    // The latest of all came on the oldest day, so it sets the axis of the newest days too.
    const { plan, older, rows } = nights("en", file([run(1, "2026-11-25T23:00:00Z")], until(9)));
    expect(plan.days).toHaveLength(7);
    expect(older!.days).toBe(2);
    expect(older!.plan.days.map((one) => one.label)).toEqual(["November 25, 2026", "November 26, 2026"]);
    expect([...older!.plan.days, ...plan.days].map((one) => one.label)).toEqual([...new Set(rows.map((row) => row[0]))]);
    expect([...older!.plan.bars, ...plan.bars].map((bar) => bar.due)).toEqual(startTimes(NIGHT_TIMES, "2026-11-24T23:11:58Z", until(9)));
    expect(plan.ticks).toEqual(older!.plan.ticks);
    expect(plan.ticks.at(-1)!.label).toBe("24");
  });

  it("says how many older nights there are, one or more, in every language", () => {
    expect(LANGS.map((lang) => [ALL_WORDS[lang].how.nights.older(1), ALL_WORDS[lang].how.nights.older(3)])).toEqual([
      ["1 older night", "3 older nights"],
      ["1 noche anterior", "3 noches anteriores"],
      ["1 nuit plus ancienne", "3 nuits plus anciennes"],
    ]);
  });

  it("says up to which day it goes", () => {
    // The last whole day before the file's end, which moves with each import.
    const last = new Date(Date.parse(FILE.until) - 1);
    expect(FILE.until).toMatch(/T00:00:00Z$/);
    expect(nights("en").asOf).toContain(last.toLocaleDateString("en-US", { timeZone: "UTC", month: "long", day: "numeric", year: "numeric" }));
    expect(nights("fr").asOf).toContain(last.toLocaleDateString("fr-FR", { timeZone: "UTC", day: "numeric", month: "long", year: "numeric" }));
  });

  it("is of the night's workflow only", () => {
    expect(() => nights("en", { ...FILE, workflow: "site.yml" })).toThrow("night's workflow");
    expect(() => nightsPlan([], WORDS)).toThrow();
    // A red run's longer words go under its bar.
    const plan = nightsPlan(matched(["02:17"], file([run(1, "2026-11-25T20:00:00Z", "failure", ["a", "b"])], "2026-11-26T00:00:00Z")), { ...WORDS, red: (n) => `✗ ${n} jobs red, more` });
    expect(plan.bars[0]).toMatchObject({ labelX: plan.x0 });
    expect(plan.bars[0]!.labelY).toBeGreaterThan(plan.bars[0]!.y + 14);
  });
});

describe("the nights' files", () => {
  it("are each named with the start of its SHA-256", async () => {
    const { createHash } = await import("node:crypto");
    const { readFileSync } = await import("node:fs");
    const sha = (path: string) => createHash("sha256").update(readFileSync(new URL(path, import.meta.url), "utf8")).digest("hex").slice(0, 12);
    expect(nights("en").files).toEqual([{ file: "nights.json", print: sha("../../packages/core/data/nights.json") }, { file: "nightly-destroy.yml", print: sha("../../../.github/workflows/nightly-destroy.yml") }]);
  });
});
