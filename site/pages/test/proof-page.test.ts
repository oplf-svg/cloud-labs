import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLAIMS } from "../src/text/claims.ts";
import { asOf, linesOf, passed, failed, STAGES, type World } from "../src/text/stage.ts";
import { CHANGED_DAYS, changedFrom, changedSince, countOf, firstAsked, quoted, standing, stageOf, WORLD } from "../src/text/stages.ts";
import { named } from "../src/text/clouds.ts";
import { day } from "../src/text/paths.ts";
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
    expect(page).toContain("{proof.changed.moved(lower(proof.stages[before]), lower(proof.stages[now]))}{colon(lang)}<a href={`#${claim.id}`}>{claim.claim[lang]}</a>\n");
    // The note on a cloud counted late is a sentence of its own after the claim's, with the clouds in their colours.
    expect(page).toContain('{counted.map(({ cloud, from }) => <> <span class="counted" data-counted={cloud}><CloudText text={proof.changed.counted(cloudName(cloud), day(lang, from), named(WORLD.site.filter((one) => !counted.some((late) => late.cloud === one)), lang))} /></span></>)}');
  });

  it("says beside a move that it came only from a cloud's copy counted later, and only then", () => {
    // The day comes from the runs on file: the first deploy that asked Google's copy, not a date typed here.
    const deploys = WORLD.runs.filter((run) => run.kind === "deploy");
    const [first, second] = deploys.filter((run) => run.checks.some(({ lane }) => lane === "gcp")).map(({ date }) => date).toSorted() as [string, string];
    expect(firstAsked("gcp")).toBe(first);
    expect(firstAsked("nowhere")).toBeNull();
    // On file up to the second such deploy, and so the same whatever a later week brings: the two claims of the site that Google's
    // copy moved from shown to proven say so, and nothing else does.
    expect(changedSince(CLAIMS, new Date(Date.parse(first) - 1).toISOString(), asOf(WORLD, second)).map(({ claim, before, now, counted }) => [claim.id, before, now, counted])).toEqual([
      ["same-for-machines", "shown", "proven", [{ cloud: "gcp", from: first }]],
      ["same-bytes", "shown", "proven", [{ cloud: "gcp", from: first }]],
    ]);
    // Made up: a claim of the site, and its deploys' lines.
    const claim = CLAIMS.find(({ id }) => id === "same-bytes")!;
    const said = (lane: string, date: string, wrong = "") => ({ kind: "deploy", date, checks: ["32 addresses with the bytes that were built", "headers that protect visitors", "cookies"].map((what) => ({ lane, what, got: what === wrong ? "error" : "yes", ok: what !== wrong })) });
    const world = (...runs: ReturnType<typeof said>[]): World => ({ ...WORLD, site: ["aws", "azure", "gcp"], runs });
    const [before, after] = ["2026-12-01T00:00:00Z", "2026-12-04T00:00:00Z"];
    const note = (one: World) => changedSince([claim], "2026-12-02T00:00:00Z", one).map(({ counted }) => counted);
    // Moved only by Google's first run: the note.
    expect(note(world(said("aws", before), said("azure", before), said("gcp", after)))).toEqual([[{ cloud: "gcp", from: after }]]);
    // Moved by a cloud asked before the day too: no note, Google's first run or not.
    expect(note(world(said("aws", before), said("gcp", before), said("azure", before, "cookies"), said("azure", after)))).toEqual([[]]);
    expect(note(world(said("aws", before), said("azure", before, "cookies"), said("azure", after), said("gcp", after)))).toEqual([[]]);
    // Google's copy asked before the day: not counted late, so no note; nothing moved.
    expect(note(world(said("aws", before), said("azure", before), said("gcp", before)))).toEqual([]);
    // Every cloud first asked after the day: no cloud to say it was judged on before, so no note.
    expect(note(world(said("aws", after), said("azure", after), said("gcp", after)))).toEqual([[]]);
    // Not a claim of the site: never a note.
    for (const { claim: one, counted } of changedSince(CLAIMS.filter(({ holds }) => holds !== "site"), "1970-01-01T00:00:00Z")) expect(counted, one.id).toEqual([]);
    // The words, as a visitor reads them.
    const sentence = (lang: (typeof LANGS)[number]) => WORDS[lang].proof.changed.counted("Google Cloud", day(lang, "2026-12-04T11:00:00Z"), named(["aws", "azure"], lang));
    expect(LANGS.map(sentence)).toEqual([
      "Google Cloud's copy is counted from December 4, 2026; before that, this page judged it on AWS and Azure.",
      "La copia de Google Cloud se cuenta desde el 4 de diciembre de 2026; antes, esta página la juzgaba en AWS y Azure.",
      "La copie de Google Cloud est comptée depuis le 4 décembre 2026\u00A0; avant, cette page la jugeait sur AWS et Azure.",
    ]);
  });

  it("says one line and one run in the singular, in every language", () => {
    for (const lang of LANGS) {
      const { proof } = WORDS[lang];
      for (const said of [proof.lines, proof.older]) expect(said(1).replace("1", "N"), lang).not.toBe(said(4).replace("4", "N"));
    }
  });
});
