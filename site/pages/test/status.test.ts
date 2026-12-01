import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import { CLAIMS as REAL } from "../src/text/claims.ts";
import { AS_OF, NIGHT as NIGHTS, STATUS } from "../src/text/machines.ts";
import { WORDS } from "../src/text/recordings.ts";
import type { World } from "../src/text/stage.ts";
import { stageOf, where, WORLD } from "../src/text/stages.ts";
import { statusFile, type Said } from "../src/text/status.ts";
import { LANGS } from "../src/text/types.ts";

const CLOUDS = [{ id: "aws", name: "AWS", counts: true }, { id: "azure", name: "Azure", counts: true }, { id: "gcp", name: "Google Cloud", counts: true }, { id: "oci", name: "Oracle Cloud", counts: false }];
const ok = (lane: string) => ({ lane, what: "become a service account", got: "denied", ok: true });
const world = (more: Partial<World> = {}): World => ({ clouds: CLOUDS, site: ["aws", "azure"], runs: [{ kind: "sign-in", date: "2026-11-24T11:20:14Z", checks: [ok("aws"), ok("gcp")] }, { kind: "other", date: "2026-11-23T11:20:14Z", checks: [ok("azure")] }], ...more });
const NIGHT = { workflow: "nightly-destroy.yml", repo: "oplf-svg/cloud-labs", jobs: ["aws", "azure", "gcp"] };
const say = (id: string, standing: Said["standing"]): Said => ({ text: { fr: `${id} fr é`, es: `${id} es ñ`, en: `${id} en` }, standing, project: "cloud-labs", id });
const CLAIMS = [
  say("no-borrowing", { holds: "clouds", tests: 1, seen: { kind: "sign-in", checks: ["become a service account"], got: "denied" } }),
  say("early-yes", { holds: "clouds", tests: 1 }),
  say("pinned", { holds: "here", tests: 1 }),
  say("once", { holds: "clouds", tests: 0, seen: { kind: "sign-in", checks: [".*"], got: "denied" } }),
  say("same-bytes", { holds: "site", tests: 1 }),
  // Seen on a cloud, but not often enough on GitHub's machines.
  say("rollback", { holds: "clouds", tests: 1, often: { kind: "rollback", times: 20, checks: [] }, seen: { kind: "sign-in", checks: ["become a service account"], got: "denied" } }),
];
const read = (file: string) => JSON.parse(file);

test("says for each claim its stage and where", () => {
  const { claims, clouds, form, night, as_of } = read(statusFile(CLAIMS, world(), NIGHT));
  assert.deepEqual(claims.map((one: Record<string, unknown>) => [one["id"], one["stage"], one["on"], one["failed"], one["not_yet"]]), [
    ["no-borrowing", "shown", ["aws", "gcp"], [], ["azure"]],
    ["early-yes", "rehearsed", [], [], ["aws", "azure", "gcp"]],
    ["pinned", "proven", [], [], []],
    ["once", "planned", [], [], []],
    ["same-bytes", "rehearsed", [], [], ["aws", "azure"]],
    ["rollback", "planned", [], [], []],
  ]);
  assert.deepEqual([form, as_of, clouds], [1, "2026-11-24T11:20:14Z", [{ id: "aws", name: "AWS" }, { id: "azure", name: "Azure" }, { id: "gcp", name: "Google Cloud" }]]);
  assert.deepEqual(night, { jobs: ["aws", "azure", "gcp"], repo: "oplf-svg/cloud-labs", workflow: "nightly-destroy.yml" });
  assert.deepEqual(claims[0].title, { en: "no-borrowing en", es: "no-borrowing es ñ", fr: "no-borrowing fr é" });
});

test("says apart where a claim failed, and not as not yet", () => {
  const no = { lane: "azure", what: "become a service account", got: "allowed", ok: false };
  const { claims } = read(statusFile(CLAIMS, world({ runs: [...world().runs, { kind: "sign-in", date: "2026-11-25T11:20:14Z", checks: [no] }] }), NIGHT));
  assert.deepEqual([claims[0].on, claims[0].failed, claims[0].not_yet], [["aws", "gcp"], ["azure"], []]);
});

test("has exactly the keys of form 1, in the order of the alphabet, at every level", () => {
  const file = statusFile(CLAIMS, world(), NIGHT);
  const keys = (value: unknown): string[][] => (Array.isArray(value) ? value.flatMap(keys) : value && typeof value === "object" ? [Object.keys(value), ...Object.values(value).flatMap(keys)] : []);
  const all = new Set(keys(read(file)).map((one) => one.join()));
  assert.deepEqual(all, new Set(["as_of,claims,clouds,form,night", "failed,id,not_yet,on,project,stage,title", "en,es,fr", "id,name", "jobs,repo,workflow"]));
  assert.equal(file.endsWith("}\n"), true);
  assert.match(file, /es ñ/);
});

test("the same content gives the same bytes, whatever the order it was written in", () => {
  const other = CLAIMS.map(({ id, project, standing, text }) => ({ standing, text: { en: text.en, fr: text.fr, es: text.es }, id, project }));
  assert.equal(statusFile(other, world({ runs: world().runs.toReversed() }), { jobs: NIGHT.jobs, repo: NIGHT.repo, workflow: NIGHT.workflow }), statusFile(CLAIMS, world(), NIGHT));
});

test("stops instead of saying something that the app would read wrongly", () => {
  assert.throws(() => statusFile([], world(), NIGHT), /no claims/);
  assert.throws(() => statusFile([...CLAIMS, CLAIMS[0]!], world(), NIGHT), /same id/);
  assert.throws(() => statusFile(CLAIMS, world({ runs: [] }), NIGHT), /no run/);
  assert.throws(() => statusFile(CLAIMS, world({ runs: [{ kind: "sign-in", date: "2026-11-24", checks: [] }] }), NIGHT), /another form/);
  assert.throws(() => statusFile(CLAIMS, world({ runs: [{ kind: "sign-in", date: "2026-11-24T11:20:14+00:00", checks: [] }] }), NIGHT), /another form/);
  assert.throws(() => statusFile(CLAIMS, world(), { ...NIGHT, jobs: [] }), /no jobs/);
  assert.throws(() => statusFile(CLAIMS, world(), { ...NIGHT, jobs: ["aws", "aws", "azure", "gcp"] }), /twice/);
  assert.throws(() => statusFile(CLAIMS, world(), { ...NIGHT, jobs: ["aws", "azure"] }), /no job at night/);
  assert.throws(() => statusFile([{ ...CLAIMS[0]!, text: { en: "x".repeat(70_000), es: "y", fr: "z" } }], world(), NIGHT), /longer/);
  // More jobs at night than clouds that count is fine: the fourth one runs before it counts.
  assert.deepEqual(read(statusFile(CLAIMS, world(), { ...NIGHT, jobs: [...NIGHT.jobs, "oci"] })).night.jobs, ["aws", "azure", "gcp", "oci"]);
});

test("the file of this site says what its pages say, and nothing else", () => {
  const file = read(STATUS);
  assert.deepEqual(file.claims.map((one: { id: string }) => one.id), REAL.map(({ id }) => id));
  const typed = (id: string) => file.claims.find((one: { id: string }) => one.id === id);
  // Two of them letter by letter, so that the lines below do not only compare one way with another.
  assert.deepEqual(typed("no-borrowing"), { failed: [], id: "no-borrowing", not_yet: ["azure"], on: ["aws", "gcp"], project: "cloud-labs", stage: "shown", title: { en: "The read-only identity cannot borrow the one that deploys.", es: "La identidad de solo lectura no puede tomar prestada la que despliega.", fr: "L’identité en lecture seule ne peut pas emprunter celle qui déploie." } });
  assert.deepEqual([typed("rollback").stage, typed("rollback").on, typed("rollback").failed, typed("rollback").not_yet], ["planned", [], [], []]);
  for (const [i, claim] of REAL.entries()) {
    const said = file.claims[i];
    assert.deepEqual([said.title, said.project, said.stage], [claim.claim, claim.project, stageOf(claim)], claim.id);
    // What stands next to it on the page, in every language, has the names of exactly these clouds.
    for (const lang of LANGS) {
      const { on, off, notYet } = where(claim, lang);
      const named = (ids: string[], text: string) => WORLD.clouds.filter(({ id, name }) => ids.includes(id) !== text.includes(name)).map(({ id }) => id);
      assert.deepEqual([named(said.on, on), named(said.failed, off), named(said.not_yet, notYet)], [[], [], []], `${claim.id} ${lang}`);
    }
  }
  assert.equal(AS_OF, WORLD.runs.map(({ date }) => date).toSorted().at(-1));
  assert.equal(file.as_of, AS_OF);
  assert.deepEqual(file.night, NIGHTS);
  assert.deepEqual([NIGHTS.repo, NIGHTS.workflow], ["oplf-svg/cloud-labs", "nightly-destroy.yml"]);
  assert.ok(readFileSync(new URL("../src/text/machines.ts", import.meta.url), "utf8").includes(`/.github/workflows/${NIGHTS.workflow}?raw"`));
  // Nothing in it is hidden: whatever does not come from a claim stands under them, in the same letters.
  const page = readFileSync(new URL("../src/pages/[...lang]/proof.astro", import.meta.url), "utf8");
  for (const part of ['<a href="/status.json">status.json</a>', "<code>{AS_OF}</code>", "<code>{NIGHT.repo}</code>", "<code>{NIGHT.workflow}</code>", '<code>{NIGHT.jobs.join(", ")}</code>']) assert.ok(page.includes(part), part);
  for (const lang of LANGS) for (const text of Object.values(WORDS[lang].proof.machines)) assert.ok(text.length > 10, lang);
});

test("the jobs of the night are read from its own file, and every cloud that counts is among them", () => {
  const workflow = readFileSync(new URL("../../../.github/workflows/nightly-destroy.yml", import.meta.url), "utf8");
  assert.deepEqual(NIGHTS.jobs, ["aws", "azure", "gcp", "github", "tell"]);
  for (const job of NIGHTS.jobs) assert.match(workflow, new RegExp(`^  ${job}:$`, "m"));
  for (const { id } of WORLD.clouds.filter(({ counts }) => counts)) assert.ok(NIGHTS.jobs.includes(id), id);
});
