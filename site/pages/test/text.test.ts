import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLAIMS, RULES, STOP_ALARMS, stopLimit } from "../src/text/claims.ts";
import { CLOUDS } from "../src/text/clouds.ts";
import { NOTES } from "../src/text/notes.ts";
import { DEPLOYED, FIRST, LATEST, RUNS, WORDS, asked, recorderData, entryName, toMark, type Check } from "../src/text/recordings.ts";
import { RECEIVER_RUNS } from "../src/text/runs.ts";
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
    // The deploys on file asked every address of the three copies, Google's too since 4 December, and each was right.
    expect(at("proven")).toEqual(["no-keys", "look-only", "blocked-terms", "two-builds", "log-words", "same-for-machines", "same-bytes", "pinned", "advisories", "newer"]);
    expect(at("shown")).toEqual(["no-borrowing"]);
    // /proof/ 2: the stop's own alarm on each cloud, rehearsed on 3 and 5 December; their histories are the clouds', not imported.
    expect(at("rehearsed")).toEqual(["early-yes", "expected-plan", "only-what-was-seen", "once", "no-runaway-bill", "stop-not-started"]);
    expect(at("planned").length).toBe(CLAIMS.length - 17);
    const words = (id: string) => where(CLAIMS.find((claim) => claim.id === id)!, "en");
    expect(words("no-keys")).toEqual({ on: "AWS, Azure and Google Cloud", off: "", notYet: "" });
    expect(words("no-borrowing")).toEqual({ on: "AWS and Google Cloud", off: "", notYet: "Azure" });
    expect(words("same-for-machines")).toEqual({ on: "AWS, Azure and Google Cloud", off: "", notYet: "" });
    expect(words("only-what-was-seen")).toEqual({ on: "", off: "", notYet: "AWS, Azure and Google Cloud" });
    expect(words("pinned")).toEqual({ on: "", off: "", notYet: "" });
    expect(words("rollback")).toEqual({ on: "", off: "", notYet: "" });
    // A list without clouds would prove nothing.
    expect([WORLD.clouds.length > 2, WORLD.site, WORLD.runs.length]).toEqual([true, ["aws", "azure", "gcp"], RUNS.length + JSON.parse(read("packages/core/data/deploys.json")).runs.length + RECEIVER_RUNS.length]);
  });

  it("rests on what is typed here, and on nothing that moved by itself", () => {
    const clouds = ["no-keys", "look-only", "no-borrowing", "early-yes", "expected-plan", "nothing-left", "one-switch", "stop-not-started"];
    const signed = ["once", "last-item", "tenants", "kill-switch", "signed", "reconcile", "does-not-know", "names-the-cause", "rollback", "planted", "together", "rehearsed"];
    const site = ["only-what-was-seen", "same-for-machines", "same-bytes", "no-runaway-bill"];
    const here = ["blocked-terms", "two-builds", "log-words", "no-dangling-names", "front-door-survives", "pinned", "advisories", "newer", "own-identity"];
    const of = (holds: string, image: boolean) => CLAIMS.filter((claim) => claim.holds === holds && Boolean(claim.signed) === image).map(({ id }) => id);
    expect([of("clouds", false), of("clouds", true), of("site", false), of("here", false), CLAIMS.length]).toEqual([clouds, signed, site, here, clouds.length + signed.length + site.length + here.length]);
    expect(Object.fromEntries(CLAIMS.filter(({ seen }) => seen).map(({ id, seen }) => [id, [seen!.kind, seen!.got, seen!.checks.length]]))).toEqual({
      "no-keys": ["sign-in", "allowed", 1], "look-only": ["sign-in", "denied", 2], "no-borrowing": ["sign-in", "denied", 1], "same-for-machines": ["deploy", "yes", 2], "same-bytes": ["deploy", "yes", 3],
    });
    // Each pattern, on each cloud, finds a sentence of the newest run that is about it, and no other.
    const found = (id: string) => WORLD.clouds.map((cloud) => claimOf(id).seen!.checks.map((one) => LATEST.checks.filter(({ lane, what }) => lane === cloud.id && new RegExp(`^(?:${one})$`).test(what)).map(({ what }) => what)));
    expect(found("no-keys")).toEqual([[["sign in as gha-cloud-labs-plan"]], [["sign in as id-gha-cloud-labs-plan"]], [["sign in as the plan of cloud-labs"]]]);
    expect(found("look-only")).toEqual([[["create a network"], ["write its own state"]], [["prepare a deployment"], ["write its own state"]], [["create something"], ["write its own state"]]]);
    expect(found("no-borrowing")).toEqual([[["become gha-cloud-labs-apply"]], [[]], [["become a service account"]]]);
    expect(RULES).toEqual([["look-only", "no-borrowing"], ["log-words", "planted"], ["own-identity"], ["together"], ["together"], ["one-switch"], ["rehearsed"]]);
  });

  it("calls the newest run the latest, also if an older one was repeated after it", () => {
    for (const run of RUNS) expect(run.date <= LATEST.date && run.date >= FIRST.date, run.url).toBe(true);
    expect(read("pages/src/text/runs.ts")).toContain("runs.toSorted((a, b) => a.date.localeCompare(b.date))");
    expect([FIRST.number, claimOf("no-keys").evidence[0]!.href]).toEqual([1, LATEST.url]);
  });

  it("takes every kind of run that is on file, and a receiver's image only where the importer kept it", () => {
    const seen = { date: "2026-11-27T10:00:00Z", checks: [] };
    const image = "sha256:" + "a".repeat(64);
    expect(recorded([seen], [seen, seen], [seen, { ...seen, image }]).map(({ kind, image }) => [kind, image ?? null])).toEqual([["sign-in", null], ["deploy", null], ["deploy", null], ["live", null], ["live", image]]);
    // Images come only with the receivers' runs: the importer of the site's deploys keeps none.
    expect(recorded([{ ...seen, image }], [{ ...seen, image }]).every((run) => !("image" in run))).toBe(true);
    expect(read("pages/src/text/stages.ts")).toContain("runs: recorded(RUNS, DEPLOYS, RECEIVER_RUNS),");
    // The receivers' deploys now ask them as strangers. Each run on file is kept only with an image whose attestation the
    // importer checked, and says, of its own cloud only, the two sentences in their order.
    expect(RECEIVER_RUNS.length).toBeGreaterThan(0);
    const lanes: Record<string, string> = { "live.yml": "azure", "live-aws.yml": "aws", "live-gcp.yml": "gcp" };
    for (const run of RECEIVER_RUNS) {
      expect(run.image, run.url).toMatch(/^sha256:[0-9a-f]{64}$/);
      expect(run.checks.map(({ lane, what }) => [lane, what]), run.url).toEqual(["a delivery with a wrong signature", "a delivery without a signature"].map((what) => [lanes[run.workflow], what]));
    }
    // No claim is shown by them yet: a claim moves by these runs only once it is given a `seen` of kind live.
    expect(CLAIMS.filter((claim) => claim.seen?.kind === "live")).toEqual([]);
  });

  it("could show a signed claim by the receivers' runs, and only from a run whose image was checked", () => {
    const refused = (lane: string, ok = true) => [{ lane, what: "a delivery with a wrong signature", got: ok ? "yes" : "error", ok }, { lane, what: "a delivery without a signature", got: "yes", ok: true }];
    const claim = { holds: "clouds" as const, tests: 1, signed: true, seen: { kind: "live", checks: ["a delivery with a wrong signature", "a delivery without a signature"], got: "yes" } };
    const image = "sha256:" + "b".repeat(64);
    const world = (...runs: { checks: ReturnType<typeof refused>; image?: string }[]) => ({ ...WORLD, runs: runs.map((run, i) => ({ kind: "live", date: `2026-12-0${i + 5}T10:00:00Z`, ...run })) });
    const counted = WORLD.clouds.filter((cloud) => cloud.counts).map((cloud) => cloud.id);
    expect(stage(claim, world({ checks: refused("aws") }))).toBe("rehearsed");
    expect(stage(claim, world({ checks: refused("aws"), image }))).toBe(counted.length > 1 ? "shown" : "proven");
    expect(stage(claim, world(...counted.map((lane) => ({ checks: refused(lane), image }))))).toBe("proven");
    expect(stage(claim, world(...counted.map((lane) => ({ checks: refused(lane), image })), { checks: refused("aws", false), image }))).toBe(counted.length > 1 ? "shown" : "rehearsed");
  });

  it("lets what is said about the site be shown by its deploys, and fall back", () => {
    const said = (lane: string, wrong = "") => ["32 addresses with the bytes that were built", "each with its own type", "headers that protect visitors", "cookies"].map((what) => ({ lane, what, got: what === wrong ? "error" : "yes", ok: what !== wrong }));
    const world = (...runs: ReturnType<typeof said>[]) => ({ ...WORLD, runs: runs.map((checks, i) => ({ kind: "deploy", date: `2026-11-2${i}T10:00:00Z`, checks })) });
    const at = (id: string, ...runs: ReturnType<typeof said>[]) => stage(standing(claimOf(id)), world(...runs));
    for (const id of ["same-bytes", "same-for-machines"]) {
      // Google's copy serves the site too, so it is proven only once all three copies have said so.
      expect([at(id), at(id, said("azure")), at(id, said("azure"), said("aws")), at(id, said("azure"), said("aws"), said("gcp")), at(id, [...said("azure"), ...said("aws"), ...said("gcp")])], id).toEqual(["rehearsed", "shown", "shown", "proven", "proven"]);
      expect(at(id, [...said("azure"), ...said("aws"), ...said("gcp")], said("aws", "32 addresses with the bytes that were built")), id).toBe("shown");
    }
    expect([at("same-bytes", said("azure", "cookies")), at("same-bytes", said("azure", "headers that protect visitors")), at("same-for-machines", said("azure", "cookies")), at("same-for-machines", said("azure", "each with its own type"))]).toEqual(["rehearsed", "rehearsed", "shown", "rehearsed"]);
    // Where a newer deploy found something wrong, that is said, and not that it was never asked.
    expect(where(claimOf("same-bytes"), "en", world([...said("azure"), ...said("aws"), ...said("gcp")], said("aws", "cookies")))).toEqual({ on: "Azure and Google Cloud", off: "AWS", notYet: "" });
    expect(where(claimOf("same-bytes"), "en", world(said("azure")))).toEqual({ on: "Azure", off: "", notYet: "AWS and Google Cloud" });
    // No deploy has said anything about the plan yet, so it shows nothing of it.
    expect(at("no-runaway-bill", [...said("azure"), ...said("aws")])).toBe("rehearsed");
  });

  it("puts on the pages what the rule says, and nothing typed", () => {
    const page = (name: string) => readFileSync(new URL(`../src/pages/[...lang]/${name}.astro`, import.meta.url), "utf8");
    for (const part of ["CLAIMS.filter((claim) => stageOf(claim) === stage)", "class={`status ${stage}`}>{proof.stages[stage]}<", "{proof.about[stage]}", "whereSaid(claim, lang, proof)", '{said.length > 0 && <p class="where">', '<span class="cloud-name" data-cloud={piece.cloud}>{piece.text}</span> : piece.text', "<CloudText text={claim.claim[lang]} /></p>", "<a class=\"anchor\" href={`#${claim.id}`}>{proof.link}{colon(lang)}{claim.name[lang]}</a>", "claim.evidence.map((link) => <li><a href={link.href}>{link.text[lang]}</a></li>)", '{claim.limit && <p class="limit">{proof.limit}{colon(lang)}<CloudText text={claim.limit[lang]} /></p>}', "[...RUNS.map((run) => ({ run, workflow: \"sign-in.yml\" })), ...DEPLOYED.map((run) => ({ run, workflow: \"site.yml\" }))]"]) expect(page("proof"), part).toContain(part);
    for (const part of ["stageOfAll(RULES[i]!)", "class={`status ${stage}`}>{proof.stages[stage]}<"]) expect(page("how"), part).toContain(part);
    expect(page("index")).toContain("doors.count(countOf(CLAIMS.filter((claim) => claim.doors.includes(door))))");
    expect(page("index")).toContain("{words.hero.lead(everyCloud(lang))}");
    expect(readFileSync(new URL("../src/layouts/Page.astro", import.meta.url), "utf8")).toContain("content={description ?? words.description(everyCloud(lang))}");
    for (const name of ["proof", "index"]) expect(page(name), name).not.toMatch(/"(?:proven|shown|rehearsed)"/);
    // One green run says little about it, so it is not even rehearsed before it was right twenty times in a row.
    expect(CLAIMS.filter(({ often }) => often).map(({ id, often }) => [id, often!.times, often!.checks.length])).toEqual([["rollback", 20, 4]]);
  });

  it("lets a rule be as far as the claim that is furthest behind", () => {
    for (const lang of LANGS) expect(WORDS[lang].how.agents.rules.length, lang).toBe(RULES.length);
    expect(RULES.map(stageOfAll)).toEqual(["shown", "planned", "planned", "planned", "planned", "planned", "planned"]);
    for (const rule of RULES) expect(rule.length).toBeGreaterThan(0);
    expect(() => stageOfAll(["no-such-claim"])).toThrow(/no-such-claim/);
  });

  it("points to files that exist", () => {
    const here = "https://github.com/oplf-svg/cloud-labs/blob/main/";
    const files = CLAIMS.flatMap((claim) => claim.evidence).map((link) => link.href).filter((href) => href.startsWith(here));
    expect(files.length).toBeGreaterThan(10);
    for (const href of files) expect(existsSync(new URL(`../../../${href.slice(here.length)}`, import.meta.url)), href).toBe(true);
  });

  it("says the stop's own alarm cloud by cloud, for every cloud, and on none of them only", () => {
    const limit = claimOf("stop-not-started").limit!;
    expect(Object.keys(STOP_ALARMS)).toEqual(CLOUDS.map(({ id }) => id));
    for (const lang of LANGS) {
      // Each sentence names its own cloud and no other, and the limit has them in the order of clouds.json.
      for (const cloud of CLOUDS) for (const other of CLOUDS) expect(STOP_ALARMS[cloud.id]![lang].includes(other.name), `${cloud.id} ${other.id} ${lang}`).toBe(cloud === other);
      const at = CLOUDS.map(({ name }) => limit[lang].indexOf(name));
      expect(at, lang).toEqual(at.toSorted((a, b) => a - b));
      expect(at.every((one) => one >= 0), lang).toBe(true);
      expect(limit[lang], lang).not.toMatch(/only:|Solo en|seulement :/u);
    }
    // Each names the alarm it rests on; Azure says what it does not see.
    for (const [cloud, names] of [["aws", ["live-stop-not-started", "live-stop-failed"]], ["azure", ["alert-live-stop-failed"]], ["gcp", ["live-stop-not-started", "live-stop-failed"]]] as const) for (const lang of LANGS) for (const name of names) expect(STOP_ALARMS[cloud]![lang], `${cloud} ${lang}`).toContain(name);
    expect(LANGS.map((lang) => /cannot reach|no logra llegar|n.atteint pas/u.test(STOP_ALARMS.azure![lang]))).toEqual([true, true, true]);
    // The evidence: the tests and the rehearsal of each cloud.
    const hrefs = claimOf("stop-not-started").evidence.map(({ href }) => href.replace("https://github.com/oplf-svg/cloud-labs/", ""));
    expect(hrefs).toEqual(expect.arrayContaining(["blob/main/live-aws/infra/tests/live-aws.tftest.hcl", "blob/main/live/infra/tests/live.tftest.hcl", "blob/main/live-gcp/infra/tests/live-gcp.tftest.hcl", "pull/43", "pull/45", "pull/80", "pull/81"]));
    // A cloud that joins without its sentence stops the build.
    expect(() => stopLimit([...CLOUDS, { id: "oci", name: "Oracle Cloud", counts: true }])).toThrow(/no stop alarm is said for oci/);
  });

  it("has a claim behind every door, and no two with the same id", () => {
    for (const door of DOORS) expect(CLAIMS.filter((claim) => claim.doors.includes(door)).length, door).toBeGreaterThan(0);
    expect(new Set(CLAIMS.map((claim) => claim.id)).size).toBe(CLAIMS.length);
    expect(new Set(CLAIMS.map(stageOf))).toEqual(new Set(STAGES));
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
    expect(LANGS.map((lang) => entryName({ number: 8, attempt: 2 }, WORDS[lang]))).toEqual(["Run 8 (2)", "Ejecución 8 (2)", "Exécution 8 (2)"]);
    expect([entryName({ number: 8 }, WORDS.en), entryName({ number: 8, attempt: 1 }, WORDS.en)]).toEqual(["Run 8", "Run 8"]);
    expect(new Set(RUNS.map((run) => entryName(run, WORDS.en))).size).toBe(RUNS.length);
  });

  it("shows what a deploy asked with the answer that has to come, and a line that no run said in the site's own words", () => {
    const check = (what: string, ok = true, got = "yes"): Check => ({ at: 0, lane: "aws", what, got, ok, ...(ok ? {} : { wanted: "yes" }) });
    expect([asked(check("cookies"), WORDS.en), asked(check("18 addresses with the bytes that were built", false, "error"), WORDS.en), asked(check("read the state of webhook-platform"), WORDS.en)]).toEqual([{ text: "cookies: none", own: false }, { text: "18 addresses with the bytes that were built: all", own: false }, { text: "read the state of webhook-platform", own: false }]);
    // Only the whole sentence: a sign-in check that ends like one of a deploy keeps its own words.
    expect(asked(check("no cookies"), WORDS.en).text).toBe("no cookies");
    for (const lang of LANGS) {
      const { unsaid } = WORDS[lang].recorder;
      expect([asked(check("end with an answer", false, "error"), WORDS[lang]), asked(check("0 addresses with the bytes that were built", true, "nothing there"), WORDS[lang]), asked(check("0 addresses with the bytes that were built", false, "error"), WORDS[lang])]).toEqual([{ text: unsaid.ended, own: true }, { text: unsaid.off, own: true }, { text: unsaid.none, own: true }]);
      expect(new Set(Object.values(unsaid)).size, lang).toBe(3);
      expect(toMark(check("end with an answer", false, "error"), WORDS[lang]).what).toBe(unsaid.ended);
    }
    // On file: each deploy's check, as shown, ends with its answer, but where none was asked.
    const shown = DEPLOYED.flatMap((run) => run.checks).map((one) => asked(one, WORDS.en));
    expect([...new Set(shown.filter(({ own }) => own).map(({ text }) => text))]).toEqual([WORDS.en.recorder.unsaid.off, WORDS.en.recorder.unsaid.none]);
    // Google's copy ignores what is sent to it, where the others refuse it.
    expect(shown.filter(({ own, text }) => !own && !/: (?:all|none|404 and its page|moved there|moved to TLS|refused|ignored)$/.test(text))).toEqual([]);
    const page = readFileSync(new URL("../src/components/CheckList.astro", import.meta.url), "utf8");
    expect(page).toContain('{said.own ? said.text : <code lang="en">{said.text}</code>}');
  });

  it("never turns a check that was not as intended into a good mark", () => {
    for (const run of RUNS) for (const check of run.checks) expect(toMark(check, WORDS.en).kind === "wrong").toBe(!check.ok);
  });
});
