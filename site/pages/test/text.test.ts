import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLAIMS, RULES } from "../src/text/claims.ts";
import { NOTES } from "../src/text/notes.ts";
import { FIRST, LATEST, RUNS, WORDS, recorderData, runName, toMark, wrongIn, type Check } from "../src/text/recordings.ts";
import { stage } from "../src/text/stage.ts";
import { claimOf, recorded, stageOf, stageOfAll, standing, where, WORLD } from "../src/text/stages.ts";
import { DOORS, LANGS, STAGES } from "../src/text/types.ts";

const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

/** Every piece of text, with where it is. */
function* texts(value: unknown, path = ""): Generator<[string, string]> {
  if (typeof value === "string") yield [path, value];
  else if (Array.isArray(value)) for (const [i, item] of value.entries()) yield* texts(item, `${path}[${i}]`);
  else if (value && typeof value === "object") for (const [key, item] of Object.entries(value)) yield* texts(item, `${path}.${key}`);
}

describe("words", () => {
  it("has no empty text in any language", () => {
    for (const lang of LANGS) for (const [path, text] of texts(WORDS[lang])) expect(text.trim(), `${lang}${path}`).not.toBe("");
    for (const [path, text] of texts([CLAIMS, NOTES])) expect(text.trim(), path).not.toBe("");
  });

  it("keeps the same blanks to fill in, in every language", () => {
    const blanks = (text: string) => [...text.matchAll(/\{\w+\}/g)].map((hit) => hit[0]).toSorted();
    for (const lang of LANGS) {
      expect(blanks(WORDS[lang].recorder.measured)).toEqual(["{kb}", "{ms}"]);
      expect(blanks(WORDS[lang].recorder.player.reading)).toEqual(["{lane}", "{n}", "{result}", "{time}", "{total}", "{what}"]);
    }
  });

  it("is translated, not copied", () => {
    for (const { id, claim } of CLAIMS) expect(new Set(Object.values(claim)).size, id).toBe(LANGS.length);
    for (const { slug, title, silent, now } of NOTES) for (const text of [title, silent, now]) expect(new Set(Object.values(text)).size, slug).toBe(LANGS.length);
  });

  it("names no person, company, account or address", () => {
    const all = [...texts([CLAIMS, NOTES, WORDS]), ...LANGS.flatMap((lang) => [...texts(recorderData(lang))])];
    for (const [path, text] of all) {
      expect(text, path).not.toMatch(/[\w.]+@[\w-]+\.\w+/);
      expect(text, path).not.toMatch(/\b\d{12}\b(?!\/)|arn:aws|tfstate-?[0-9a-f]{8}|[0-9a-f]{8}-[0-9a-f]{4}-/);
    }
  });
});

describe("claims", () => {
  it("has evidence for what is rehearsed or more, and none for what is to come", () => {
    for (const claim of CLAIMS) {
      expect(claim.evidence.length > 0, claim.id).toBe(stageOf(claim) !== "planned");
      for (const { href } of claim.evidence) expect(href, claim.id).toMatch(/^https:\/\/github\.com\/oplf-svg\//);
      // A file in another repository is named at its commit, because nothing here sees whether it is still there.
      for (const { href } of claim.evidence) if (!href.startsWith("https://github.com/oplf-svg/cloud-labs/")) expect(href, claim.id).toMatch(/\/blob\/[0-9a-f]{40}\/|\/actions\/runs\/\d+$/);
    }
  });

  it("counts every claim in exactly one stage, worked out from what was recorded", () => {
    const at = (stage: string) => CLAIMS.filter((claim) => stageOf(claim) === stage).map(({ id }) => id);
    expect(at("proven")).toEqual(["no-keys", "look-only", "blocked-terms", "two-builds", "log-words", "pinned"]);
    expect(at("shown")).toEqual(["no-borrowing"]);
    expect(at("rehearsed")).toEqual(["early-yes", "expected-plan", "only-what-was-seen", "same-for-machines", "same-bytes", "once", "no-runaway-bill"]);
    expect(at("planned").length).toBe(CLAIMS.length - 14);
    const words = (id: string) => where(CLAIMS.find((claim) => claim.id === id)!, "en");
    expect(words("no-keys")).toEqual({ on: "AWS, Azure and Google Cloud", notYet: "" });
    expect(words("no-borrowing")).toEqual({ on: "AWS and Google Cloud", notYet: "Azure" });
    expect(words("same-for-machines")).toEqual({ on: "", notYet: "AWS and Azure" });
    expect(words("pinned")).toEqual({ on: "", notYet: "" });
    expect(words("rollback")).toEqual({ on: "", notYet: "" });
    // A list without clouds would prove nothing.
    expect([WORLD.clouds.length > 2, WORLD.site, WORLD.runs.length]).toEqual([true, ["aws", "azure"], RUNS.length + JSON.parse(read("packages/core/data/deploys.json")).runs.length]);
  });

  it("takes both kinds of runs that are on file", () => {
    const seen = { date: "2026-11-27T10:00:00Z", checks: [] };
    expect(recorded([seen], [seen, seen]).map(({ kind }) => kind)).toEqual(["sign-in", "deploy", "deploy"]);
    expect(read("pages/src/text/stages.ts")).toContain("runs: recorded(file.runs, deploys.runs),");
  });

  it("lets what is said about the site be shown by its deploys, and fall back", () => {
    const said = (lane: string, wrong = "") => ["32 addresses with the bytes that were built", "headers that protect visitors", "cookies"].map((what) => ({ lane, what, got: what === wrong ? "error" : "yes", ok: what !== wrong }));
    const at = (id: string, ...runs: ReturnType<typeof said>[]) => stage(standing(claimOf(id)), { ...WORLD, runs: runs.map((checks, i) => ({ kind: "deploy", date: `2026-11-2${i}T10:00:00Z`, checks })) });
    for (const id of ["same-bytes", "same-for-machines"]) {
      expect([at(id), at(id, said("azure")), at(id, said("azure"), said("aws")), at(id, [...said("azure"), ...said("aws")])], id).toEqual(["rehearsed", "shown", "proven", "proven"]);
      expect(at(id, [...said("azure"), ...said("aws")], said("aws", "32 addresses with the bytes that were built")), id).toBe("shown");
    }
    expect([at("same-bytes", said("azure", "cookies")), at("same-bytes", said("azure", "headers that protect visitors")), at("same-for-machines", said("azure", "cookies"))]).toEqual(["rehearsed", "rehearsed", "shown"]);
    // No deploy has said anything about the plan yet, so it shows nothing of it.
    expect(at("no-runaway-bill", [...said("azure"), ...said("aws")])).toBe("rehearsed");
  });

  it("puts on the pages what the rule says, and nothing typed", () => {
    const page = (name: string) => readFileSync(new URL(`../src/pages/[...lang]/${name}.astro`, import.meta.url), "utf8");
    for (const part of ["CLAIMS.filter((claim) => stageOf(claim) === stage)", "class={`status ${stage}`}>{proof.stages[stage]}<", "{proof.about[stage]}", "on && proof.on(on)", "notYet && proof.notYet(notYet)"]) expect(page("proof"), part).toContain(part);
    for (const part of ["stageOfAll(RULES[i]!)", "class={`status ${stage}`}>{proof.stages[stage]}<"]) expect(page("how"), part).toContain(part);
    expect(page("index")).toContain("doors.count(countOf(CLAIMS.filter((claim) => claim.doors.includes(door))))");
    for (const name of ["proof", "index"]) expect(page(name), name).not.toMatch(/"(?:proven|shown|rehearsed)"/);
    // One green run says little about it, so it is not even rehearsed before it was right twenty times in a row.
    expect(CLAIMS.filter(({ often }) => often).map(({ id, often }) => [id, often!.times, often!.checks.length])).toEqual([["rollback", 20, 4]]);
  });

  it("lets a rule be as far as the claim that is furthest behind", () => {
    for (const lang of LANGS) expect(WORDS[lang].how.agents.rules.length, lang).toBe(RULES.length);
    expect(RULES.map(stageOfAll)).toEqual(["shown", "proven", "planned", "planned", "planned", "planned", "planned"]);
    for (const rule of RULES) expect(rule.length).toBeGreaterThan(0);
    expect(() => stageOfAll(["no-such-claim"])).toThrow(/no-such-claim/);
  });

  it("points to files that exist", () => {
    const here = "https://github.com/oplf-svg/cloud-labs/blob/main/";
    const files = CLAIMS.flatMap((claim) => claim.evidence).map((link) => link.href).filter((href) => href.startsWith(here));
    expect(files.length).toBeGreaterThan(10);
    for (const href of files) expect(existsSync(new URL(`../../../${href.slice(here.length)}`, import.meta.url)), href).toBe(true);
  });

  it("has a claim behind every door, and no two with the same id", () => {
    for (const door of DOORS) expect(CLAIMS.filter((claim) => claim.doors.includes(door)).length, door).toBeGreaterThan(0);
    expect(new Set(CLAIMS.map((claim) => claim.id)).size).toBe(CLAIMS.length);
    expect(new Set(CLAIMS.map(stageOf))).toEqual(new Set(STAGES));
  });

  it("does not call the read-only sign-in proven if the latest run was not as intended", () => {
    expect(wrongIn(LATEST.checks)).toBe(0);
  });
});

describe("recordings", () => {
  it("starts with a real run and marks the example as one", () => {
    for (const lang of LANGS) {
      const { recordings } = recorderData(lang);
      expect(recordings.map(({ id, real }) => [id, real])).toEqual([["latest", true], ["first", true], ["day", false], ["attack", false]]);
      for (const { real, url, unseen } of recordings) expect([url !== undefined, unseen === undefined]).toEqual([real, real]);
      for (const { marks, unseen, lanes, length } of recordings) {
        for (const mark of [...marks, ...(unseen ?? [])]) {
          expect(lanes.map((lane) => lane.id)).toContain(mark.lane);
          expect(mark.at).toBeLessThanOrEqual(length);
        }
      }
    }
  });

  it("shows the failed check of the first run as it was", () => {
    const wrong = FIRST.checks.filter((check) => !check.ok).map((check) => toMark(check, WORDS.en));
    expect(wrong).toEqual([expect.objectContaining({ kind: "wrong", what: "read the state of webhook-platform", result: "Let in, but it should be refused" })]);
  });

  it("says of every wrong answer what came and what should have come", () => {
    for (const lang of LANGS) {
      const { got, wanted } = WORDS[lang].recorder;
      const said = new Set<string>();
      for (const came of Object.keys(got)) {
        for (const should of Object.keys(wanted).filter((answer) => answer !== came)) {
          const { kind, result } = toMark({ at: 0, lane: "aws", what: "x", got: came, wanted: should, ok: false }, WORDS[lang]);
          expect(kind).toBe("wrong");
          expect(result, lang).toMatch(/^\p{Lu}[^,\p{Lu}]*[^,\p{Lu}\s], [^,\p{Lu}]+$/u);
          said.add(result);
        }
      }
      expect(said.size, lang).toBe(16);
    }
    for (const run of RUNS) for (const check of run.checks as Check[]) expect([check.got in WORDS.en.recorder.got, (check.wanted ?? "yes") in WORDS.en.recorder.wanted]).toEqual([true, true]);
  });

  it("tells the times of a repeated run apart", () => {
    expect(LANGS.map((lang) => runName({ number: 8, attempt: 2 }, WORDS[lang]))).toEqual(["Run 8 (2)", "Ejecución 8 (2)", "Exécution 8 (2)"]);
    expect(runName({ number: 8 }, WORDS.en)).toBe("Run 8");
    expect(new Set(RUNS.map((run) => runName(run, WORDS.en))).size).toBe(RUNS.length);
  });

  it("never turns a check that was not as intended into a good mark", () => {
    for (const run of RUNS) for (const check of run.checks) expect(toMark(check, WORDS.en).kind === "wrong").toBe(!check.ok);
  });
});
