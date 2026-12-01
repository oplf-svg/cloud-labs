import assert from "node:assert/strict";
import { test } from "vitest";
import { couldFail, failed, inARow, names, passed, stage, wanted, weakest, type Check, type Recorded, type Standing, type World } from "../src/text/stage.ts";

const CLOUDS = [{ id: "aws", name: "AWS", counts: true }, { id: "azure", name: "Azure", counts: true }, { id: "gcp", name: "Google Cloud", counts: true }];
const NEXT = { id: "oci", name: "Oracle Cloud", counts: false };
const ok = (lane: string, what = "keep every order once"): Check => ({ lane, what, got: "yes", ok: true });
const run = (checks: Check[], more: Partial<Recorded> = {}): Recorded => ({ kind: "once", date: "2026-12-10T10:00:00Z", image: "sha256:0a", checks, ...more });
const world = (runs: Recorded[], more: Partial<World> = {}): World => ({ clouds: CLOUDS, site: ["aws", "azure"], runs, ...more });
const ONCE: Standing = { holds: "clouds", tests: 3, signed: true, seen: { kind: "once", checks: ["keep every order once"], got: "yes" } };
const ALL = [ok("aws"), ok("azure"), ok("gcp")];

test("climbs from not built to rehearsed, shown and proven", () => {
  assert.equal(stage({ ...ONCE, tests: 0 }, world([])), "planned");
  assert.equal(stage({ ...ONCE, tests: 0 }, world([run(ALL)])), "planned");
  assert.equal(stage(ONCE, world([])), "rehearsed");
  assert.equal(stage({ ...ONCE, seen: undefined }, world([run(ALL)])), "rehearsed");
  for (const lane of ["aws", "azure", "gcp"]) assert.equal(stage(ONCE, world([run([ok(lane)])])), "shown", lane);
  assert.equal(stage(ONCE, world([run([ok("aws"), ok("gcp")])])), "shown");
  assert.equal(stage(ONCE, world([run(ALL)])), "proven");
});

test("each cloud may have been shown in a run of its own", () => {
  assert.equal(stage(ONCE, world([run([ok("aws")]), run([ok("azure")]), run([ok("gcp")])])), "proven");
  assert.deepEqual(passed(ONCE, world([run([ok("gcp")]), run([ok("aws")])])), ["aws", "gcp"]);
});

test("a wrong, an empty or a missing answer is no pass, and one bad check is enough", () => {
  const wrong = { ...ok("gcp"), ok: false };
  const empty = { ...ok("gcp"), got: "nothing there" };
  for (const checks of [[wrong], [empty], [ok("gcp"), wrong], [empty, ok("gcp")], [ok("gcp", "do something else")], [ok("gcp", "keep every order once, or twice")], []])
    assert.deepEqual(passed(ONCE, world([run([ok("aws"), ok("azure"), ...checks])])), ["aws", "azure"], JSON.stringify(checks));
  const both: Standing = { ...ONCE, seen: { kind: "once", checks: ["keep every order once", "refuse every forged one"], got: "yes" } };
  const second = (lane: string) => ok(lane, "refuse every forged one");
  assert.equal(stage(both, world([run([...ALL, second("aws"), second("azure"), { ...second("gcp"), ok: false }])])), "shown");
  // Each of its sentences has to be there. One of them says nothing about the other.
  assert.deepEqual(passed(both, world([run([...ALL, second("azure")])])), ["azure"]);
  assert.equal(stage({ ...both, seen: { ...both.seen!, checks: [] } }, world([run([...ALL, ...["aws", "azure", "gcp"].map(second)])])), "rehearsed");
});

test("says where it failed, and takes no other answer for a right one", () => {
  const said = (...checks: Check[]) => world([run([ok("aws"), ...checks])]);
  const of = (one: World) => [passed(ONCE, one), failed(ONCE, one)];
  assert.deepEqual(of(said(ok("azure"))), [["aws", "azure"], []]);
  assert.deepEqual(of(said({ ...ok("azure"), ok: false })), [["aws"], ["azure"]]);
  assert.deepEqual(of(said({ ...ok("azure"), ok: false, got: "nothing there" })), [["aws"], ["azure"]]);
  // "ok" beside an answer that is not the one that has to come, for example "create a network: allowed".
  assert.deepEqual(of(said({ ...ok("azure"), got: "allowed" })), [["aws"], ["azure"]]);
  // Nothing there, not asked, or asked something else: neither.
  for (const none of [[{ ...ok("azure"), got: "nothing there" }], [], [ok("azure", "do something else")]]) assert.deepEqual(of(said(...none)), [["aws"], []]);
  // It broke off before it came to this: the newest run has not shown it, whatever an older one did.
  const refused = { ...ok("azure", "sign in"), ok: false };
  assert.deepEqual(of(said(refused)), [["aws"], ["azure"]]);
  assert.deepEqual(of(world([run([ok("azure")]), run([refused], { date: "2026-12-11T10:00:00Z" })])), [[], ["azure"]]);
  // It came to this and it was right, and something else was wrong: that is for another claim.
  assert.deepEqual(of(said(ok("azure"), { ...ok("azure", "do something else"), ok: false })), [["aws", "azure"], []]);
  assert.deepEqual(of(said({ ...ok("azure"), got: "nothing there" }, { ...ok("azure", "do something else"), ok: false })), [["aws"], []]);
  // A newer run that went well is what counts.
  const bad = run([{ ...ok("azure"), ok: false }]);
  assert.deepEqual(of(world([bad, run([ok("azure")], { date: "2026-12-11T10:00:00Z" })])), [["azure"], []]);
  assert.deepEqual(of(world([run([ok("azure")]), { ...bad, date: "2026-12-11T10:00:00Z" }])), [[], ["azure"]]);
  assert.equal(stage(ONCE, world([bad])), "rehearsed");
});

test("the newest run decides, and a claim can fall back", () => {
  const bad = run([{ ...ok("azure"), ok: false }], { date: "2026-12-11T10:00:00Z" });
  assert.equal(stage(ONCE, world([run(ALL), bad])), "shown");
  assert.equal(stage(ONCE, world([bad, run(ALL)])), "shown");
  assert.equal(stage(ONCE, world([run(ALL, { date: "2026-12-12T10:00:00Z" }), bad])), "proven");
  // A newer run of something else, or one that did not ask this cloud, says nothing about it.
  assert.equal(stage(ONCE, world([run(ALL), run([{ ...ok("azure"), ok: false }], { kind: "sign-in", date: "2026-12-13T10:00:00Z" })])), "proven");
  assert.equal(stage(ONCE, world([run(ALL), run([ok("aws")], { date: "2026-12-13T10:00:00Z" })])), "proven");
});

test("where one green run says little, it is rehearsed only after enough of them in a row", () => {
  const OFTEN: Standing = { holds: "clouds", tests: 2, often: { kind: "rollback", times: 20, checks: ["row 8 was tried", "row 9 was tried"] }, seen: { kind: "rollback", checks: ["a bad release went back"], got: "yes" } };
  const said = (times: number, more: Check[] = [], date = "2026-12-10T10:00:00Z") => run([ok("ci", `right ${times} times in a row`), ok("ci", "row 8 was tried"), ok("ci", "row 9 was tried"), ...more], { kind: "rollback", date });
  const at = (...runs: Recorded[]) => stage(OFTEN, world(runs));
  assert.deepEqual([at(), at(said(3)), at(said(19)), at(said(20)), at(said(21)), at(said(100))], ["planned", "planned", "planned", "rehearsed", "rehearsed", "rehearsed"]);
  assert.deepEqual([inARow(OFTEN, world([said(20)])), inARow({ ...OFTEN, often: undefined }, world([said(20)]))], [20, 0]);
  assert.equal(stage({ ...OFTEN, tests: 0 }, world([said(20)])), "planned");
  // Said twice, nobody knows which of them holds.
  assert.equal(at(said(20, [ok("ci", "right 21 times in a row")])), "planned");
  // One wrong or empty answer, a row that was not tried, or another sentence, and it has not counted.
  for (const more of [{ ...ok("ci", "row 14 was tried"), ok: false }, { ...ok("ci", "row 14 was tried"), got: "nothing there" }]) assert.equal(at(said(20, [more])), "planned");
  assert.equal(at(run([ok("ci", "right 20 times in a row"), ok("ci", "row 8 was tried")], { kind: "rollback" })), "planned");
  for (const what of ["right 20 times in a row, nearly", "not right 20 times in a row", "right 20 times"]) assert.equal(at(run([ok("ci", what), ok("ci", "row 8 was tried"), ok("ci", "row 9 was tried")], { kind: "rollback" })), "planned", what);
  // The newest run decides, and only one of this kind on GitHub's machines.
  assert.equal(at(said(20), said(3, [], "2026-12-11T10:00:00Z")), "planned");
  assert.equal(at(said(3), said(20, [], "2026-12-11T10:00:00Z")), "rehearsed");
  assert.equal(at({ ...said(20), kind: "once" }), "planned");
  assert.equal(at(run(["right 20 times in a row", "row 8 was tried", "row 9 was tried"].map((what) => ok("aws", what)), { kind: "rollback" })), "planned");
  assert.equal(at(said(20), run([ok("aws", "a bad release went back")], { kind: "rollback", date: "2026-12-12T10:00:00Z" })), "shown");
  // Being right on a cloud does not stand in for it.
  assert.equal(at(run([ok("aws"), ok("azure"), ok("gcp")].map((check) => ({ ...check, what: "a bad release went back" })), { kind: "rollback" })), "planned");
});

test("says how many of 100 could still fail", () => {
  assert.deepEqual([1, 3, 20, 59, 299].map(couldFail), [95, 64, 14, 5, 1]);
});

test("an image counts only if its signature was checked", () => {
  const unsigned = run(ALL, { image: undefined });
  assert.equal(stage(ONCE, world([unsigned])), "rehearsed");
  assert.equal(stage({ ...ONCE, signed: false }, world([unsigned])), "proven");
});

test("nothing counts to three: the list says which clouds there are", () => {
  const four = world([run(ALL)], { clouds: [...CLOUDS, { ...NEXT, counts: true }] });
  assert.equal(stage(ONCE, four), "shown");
  assert.equal(stage(ONCE, world([run([...ALL, ok("oci")])], { clouds: four.clouds })), "proven");
  assert.equal(stage(ONCE, world([run(ALL)], { clouds: [...CLOUDS, NEXT] })), "proven");
  assert.equal(stage(ONCE, world([run([ok("oci")])], { clouds: [...CLOUDS, NEXT] })), "rehearsed");
  assert.equal(stage(ONCE, world([run([ok("aws")])], { clouds: CLOUDS.slice(0, 1) })), "proven");
  assert.deepEqual(wanted(ONCE, four), ["aws", "azure", "gcp", "oci"]);
});

test("an empty list proves nothing", () => {
  assert.equal(stage(ONCE, world([run(ALL)], { clouds: [] })), "rehearsed");
  assert.equal(stage({ ...ONCE, holds: "site" }, world([run(ALL)], { site: [] })), "rehearsed");
});

test("a claim about this site needs the clouds that serve it, and no others", () => {
  const SITE: Standing = { holds: "site", tests: 1, seen: { kind: "deploy", checks: ["\\d+ addresses with the bytes that were built"], got: "yes" } };
  const line = (lane: string) => ok(lane, "31 addresses with the bytes that were built");
  assert.equal(stage(SITE, world([run([line("azure")], { kind: "deploy" })])), "shown");
  assert.equal(stage(SITE, world([run([line("azure"), line("aws")], { kind: "deploy" })])), "proven");
});

test("what has nothing to do with a cloud is proven where it holds", () => {
  assert.equal(stage({ holds: "here", tests: 1 }, world([])), "proven");
  assert.equal(stage({ holds: "here", tests: 0 }, world([])), "planned");
});

test("a rule is as far as the claim that is furthest behind", () => {
  assert.equal(weakest(["proven", "shown"]), "shown");
  assert.equal(weakest(["proven", "planned", "rehearsed"]), "planned");
  assert.equal(weakest(["proven"]), "proven");
  assert.equal(weakest([]), "planned");
});

test("names the clouds in the language of the page", () => {
  const four = [...CLOUDS, NEXT];
  assert.equal(names(["aws", "azure", "gcp"], four, "en"), "AWS, Azure and Google Cloud");
  assert.equal(names(["gcp", "aws"], four, "es"), "AWS y Google Cloud");
  assert.equal(names(["aws", "azure", "gcp", "oci"], four, "fr"), "AWS, Azure, Google Cloud et Oracle Cloud");
  assert.equal(names(["azure"], four, "en"), "Azure");
});
