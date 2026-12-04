import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLAIMS } from "../src/text/claims.ts";
import { asOf, linesOf, passed, failed, STAGES, type World } from "../src/text/stage.ts";
import { CHANGED_DAYS, changedFrom, changedSince, countOf, quoted, standing, stageOf, WORLD } from "../src/text/stages.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const whole = (pattern: string) => new RegExp(`^(?:${pattern})$`);

describe("/proof/ 1, from the runs on file", () => {
  it("quotes, for each claim and cloud, exactly the lines that its stage stands on, from the run that decides it", () => {
    let lines = 0;
    for (const claim of CLAIMS) {
      const said = quoted(claim);
      if (!claim.seen) {
        expect(said, claim.id).toEqual([]);
        continue;
      }
      for (const { cloud, date, checks } of said) {
        // The run of that kind that asked on that cloud, with nothing newer on file that asked there too.
        const asking = WORLD.runs.filter((run) => run.kind === claim.seen!.kind && run.checks.some((check) => check.lane === cloud));
        expect(date, `${claim.id} ${cloud}`).toBe(asking.map((run) => run.date).toSorted().at(-1));
        const run = asking.find((one) => one.date === date)!;
        expect(checks, `${claim.id} ${cloud}`).toEqual(run.checks.filter((check) => check.lane === cloud && claim.seen!.checks.some((one) => whole(one).test(check.what))));
        // Where it passed, every quoted line says what it should; where it failed, one does not.
        if (passed(standing(claim), WORLD).includes(cloud)) expect(checks.every((check) => check.ok && check.got === claim.seen!.got), `${claim.id} ${cloud}`).toBe(true);
        if (failed(standing(claim), WORLD).includes(cloud) && checks.length > 0) expect(checks.some((check) => !check.ok || (check.got !== claim.seen!.got && check.got !== "nothing there")), `${claim.id} ${cloud}`).toBe(true);
        lines += checks.length;
      }
    }
    expect(lines).toBeGreaterThan(10);
    expect(linesOf({ holds: "clouds", tests: 1 }, "aws", WORLD)).toBeUndefined();
  });

  it("counts every claim once, at its stage", () => {
    const counts = countOf(CLAIMS);
    expect(STAGES.reduce((sum, stage) => sum + counts[stage], 0)).toBe(CLAIMS.length);
    for (const stage of STAGES) expect(counts[stage], stage).toBe(CLAIMS.filter((claim) => stageOf(claim) === stage).length);
  });

  it("says what changed in the seven days to the newest run on file, by the runs recorded until then", () => {
    expect(CHANGED_DAYS).toBe(7);
    const newest = WORLD.runs.map((run) => run.date).toSorted().at(-1)!;
    expect(Date.parse(newest) - Date.parse(changedFrom())).toBe(7 * 86_400_000);
    // Taking away every run makes every claim that a run moved look different; taking away none changes nothing.
    expect(changedSince(CLAIMS, newest)).toEqual([]);
    const fromNothing = changedSince(CLAIMS, "1970-01-01T00:00:00Z");
    expect(fromNothing.length).toBeGreaterThan(0);
    for (const { claim, before, now } of fromNothing) {
      expect(now, claim.id).toBe(stageOf(claim));
      expect(before, claim.id).not.toBe(now);
    }
    // One claim, one cloud: a run after the time moves it, a run before it does not.
    const claim = CLAIMS.find((one) => one.seen?.kind === "sign-in")!;
    const world: World = { ...WORLD, runs: [] };
    const run = (date: string) => ({ kind: "sign-in", date, checks: WORLD.clouds.filter((cloud) => cloud.counts).flatMap((cloud) => claim.seen!.checks.map(() => ({ lane: cloud.id, what: "", got: claim.seen!.got, ok: true }))) });
    expect(asOf({ ...world, runs: [run("2026-12-01T00:00:00Z"), run("2026-12-03T00:00:00Z")] }, "2026-12-02T00:00:00Z").runs.map((one) => one.date)).toEqual(["2026-12-01T00:00:00Z"]);
    // A run recorded at that very time counts as recorded by then.
    expect(asOf({ ...world, runs: [run("2026-12-01T00:00:00Z"), run("2026-12-03T00:00:00Z")] }, "2026-12-03T00:00:00Z").runs).toHaveLength(2);
  });

  it("says what moved before the claim, which keeps its own full stop and is never followed by more punctuation", () => {
    for (const lang of LANGS) {
      const { proof } = WORDS[lang];
      for (const from of STAGES) {
        for (const to of STAGES) {
          const moved = proof.changed.moved(proof.stages[from].toLocaleLowerCase(lang), proof.stages[to].toLocaleLowerCase(lang));
          // A sentence of its own, that ends in no mark, and in French with no "de" before a vowel.
          expect(moved, lang).toMatch(/^\p{Lu}/u);
          expect(moved, lang).not.toMatch(/[.:;,!?]$/);
          if (lang === "fr") expect(moved, lang).not.toMatch(/\b[Dd]e [aeiouéèêàâîôûh]/i);
        }
      }
    }
    const page = readFileSync(new URL("../src/pages/[...lang]/proof.astro", import.meta.url), "utf8");
    expect(page).toContain("<li>{proof.changed.moved(lower(proof.stages[before]), lower(proof.stages[now]))}{colon(lang)}<a href={`#${claim.id}`}>{claim.claim[lang]}</a></li>");
  });

  it("says one line and one run in the singular, in every language", () => {
    for (const lang of LANGS) {
      const { proof } = WORDS[lang];
      for (const said of [proof.lines, proof.older]) expect(said(1).replace("1", "N"), lang).not.toBe(said(4).replace("4", "N"));
    }
  });
});
