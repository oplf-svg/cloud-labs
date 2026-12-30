import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, test } from "vitest";
import { check, door, fetchRounds, listOf } from "./fetch-arena.mjs";

const IMAGE = "a".repeat(40);
const OLD = "20270101-101010-abc123";
const NEW = "20270102-101010-abc123";
const verdictOf = (over = {}) => ({ attack: "off", by: "owner", image: IMAGE, result: "survived", why: [], down: 0, sent: 51, stored: 51, ...over });
const second = (n) => ({ at: 1000 + n, kind: "second", second: n, taken: [], refused: 0, waiting: 0, crowded: 0 });
const roundNamed = (name, over, steps = [{ at: 1000, kind: "begin" }, second(0)]) => ({ round: name, steps, healer: [], verdict: verdictOf(over) });
const LOST = { result: "won", why: ["lost"], down: 70, stored: 40 };
const made = [];
afterAll(() => made.forEach((folder) => rmSync(folder, { recursive: true, force: true })));

function folder() {
  const at = mkdtempSync(join(tmpdir(), "arena-"));
  made.push(at);
  writeFileSync(join(at, `${OLD}.json`), JSON.stringify(roundNamed(OLD)));
  writeFileSync(join(at, "README.md"), "not a round");
  return at;
}

/** A stand-in for the door: the list, and each round as text. */
function arena(files, counts, listed = files) {
  const asked = [];
  const get = async (path) => {
    asked.push(path);
    if (path === "/rounds") return Buffer.from(JSON.stringify({ counts, lost: [], rounds: listed.map((file) => ({ round: file.round, ...file.verdict })) }));
    const file = files.find((one) => path === `/rounds/${one.round}`);
    if (!file) throw new Error("no such round");
    // Its own spacing, to see that the bytes are kept.
    return Buffer.from(JSON.stringify(file, null, 1));
  };
  return { get, asked };
}

test("saves what is missing, byte for byte, also what was lost or never began, and asks for nothing that is on file", async () => {
  const at = folder();
  const lost = roundNamed(NEW, LOST);
  const unready = roundNamed("20270103-101010-abc123", { result: "unjudged", why: ["not_ready"], stored: 0 }, [{ at: 5, kind: "unready", what: ["empty"] }]);
  const died = roundNamed("20270104-101010-abc123", { result: "unjudged", why: ["part_died"], sent: 0, stored: 0 }, []);
  const { get, asked } = arena([roundNamed(OLD), lost, unready, died], { off: { survived: 1, won: 1, unjudged: 2 } });
  assert.deepEqual(await fetchRounds(get, at), { saved: [NEW, unready.round, died.round], total: 4 });
  assert.deepEqual(asked, ["/rounds", `/rounds/${NEW}`, `/rounds/${unready.round}`, `/rounds/${died.round}`]);
  assert.equal(readFileSync(join(at, `${NEW}.json`), "utf8"), JSON.stringify(lost, null, 1));
  assert.deepEqual(await fetchRounds(get, at), { saved: [], total: 4 });
});

test("takes the rounds that the real parts play, also the bad ones", () => {
  for (const name of ["off", "broken", "record", "forged", "ten", "lost-off", "lost-record", "crowded", "part-died"]) {
    const { steps, healer, verdict, attack } = JSON.parse(readFileSync(new URL(`../pages/fixtures/arena/${name}.json`, import.meta.url), "utf8"));
    const file = { round: NEW, steps, healer, verdict: { ...verdict, attack: attack ?? verdict.attack, by: "owner", image: IMAGE } };
    assert.doesNotThrow(() => check(NEW, JSON.stringify(file)), name);
  }
});

test("saves nothing if the files would not add up to the arena's counts, and takes an older round by its name", async () => {
  const at = folder();
  const older = roundNamed("20261231-101010-abc123");
  const { get } = arena([older, roundNamed(NEW)], { off: { survived: 3 } }, [roundNamed(NEW)]);
  await assert.rejects(fetchRounds(get, at), /off survived: the arena counts 3, the files would be 2\..*log of the run of the workflow arena/);
  assert.equal(readdirSync(at).length, 2);
  assert.equal((await fetchRounds(get, at, [older.round])).total, 3);
});

test("saves nothing if one round is not in its form", async () => {
  const good = roundNamed(NEW);
  for (const [i, bad] of [
    { ...good, extra: 1 },
    { ...good, round: OLD },
    { ...good, verdict: null },
    roundNamed(NEW, { result: "lost" }),
    roundNamed(NEW, { image: "0".repeat(40) }),
    roundNamed(NEW, { why: ["<b>"] }),
    roundNamed(NEW, { by: "someone@example.org" }),
    { ...good, steps: [good.steps[0], { ...second(0), waiting: -1 }, second(1)] },
    { ...good, steps: [{ at: "x", kind: "begin" }] },
    { ...good, healer: [7] },
    { ...good, steps: [good.steps[0], { ...second(0), waiting: -1 }] },
    { ...good, healer: [{ at: "soon", word: "Refused", count: 1 }] },
    { ...good, healer: [{ at: "2001-01-01T00:00:00.000Z", word: "Refused", count: 1 }] },
    // Also of a round that never began, though none of its healer's times is drawn.
    { ...good, steps: [{ at: 5, kind: "unready" }], healer: [{ at: "soon", word: "Refused", count: 1 }] },
  ].entries()) {
    assert.throws(() => check(NEW, JSON.stringify(bad)), /expected form/, String(i));
  }
  assert.throws(() => check(NEW, "<p>"), /expected form/);
  // The page says that only the owner's rounds are shown.
  for (const by of ["visitor", "again", undefined]) assert.throws(() => check(NEW, JSON.stringify(roundNamed(NEW, { by }))), /only the owner's/, String(by));
  assert.throws(() => check(NEW, JSON.stringify(good), verdictOf({ result: "won" })), /held against the list/);
  const at = folder();
  const third = { ...roundNamed("20270103-101010-abc123"), extra: 1 };
  await assert.rejects(fetchRounds(arena([good, third], { off: { survived: 3 } }).get, at), /expected form/);
  assert.equal(readdirSync(at).length, 2);
});

test("takes back what it wrote if it cannot write all", async () => {
  const at = folder();
  const two = [roundNamed(NEW), roundNamed("20270103-101010-abc123")];
  let writes = 0;
  const write = (path, body, how) => {
    writeFileSync(path, writes++ ? body.subarray(0, 5) : body, how);
    if (writes > 1) throw new Error("no room left");
  };
  await assert.rejects(fetchRounds(arena(two, { off: { survived: 3 } }).get, at, [], write), /no room left/);
  assert.deepEqual(readdirSync(at).toSorted(), [`${OLD}.json`, "README.md"]);
  // What was there before is left alone.
  const taken = (path) => {
    throw Object.assign(new Error(`${path} is there`), { code: "EEXIST" });
  };
  await assert.rejects(fetchRounds(arena(two, { off: { survived: 3 } }).get, at, [], taken), /is there/);
  assert.equal(readdirSync(at).length, 2);
});

test("stops reading an answer at the size limit", async () => {
  let pulled = 0;
  const endless = new ReadableStream({ pull: (stream) => (++pulled > 100 ? stream.close() : stream.enqueue(new Uint8Array(100_000))) });
  const get = door("https://abcdefghij.lambda-url.eu-west-2.on.aws", async () => new Response(endless));
  await assert.rejects(get("/rounds"), /expected form/);
  assert.ok(pulled < 20, `${pulled} pieces were read`);
});

test("never makes a path of what it was not sure of", async () => {
  for (const name of ["../x", "20270101-101010-ABC123", 7]) assert.throws(() => listOf(JSON.stringify({ counts: {}, lost: [], rounds: [{ round: name }] })), /expected form/);
  assert.throws(() => listOf(JSON.stringify({ counts: { off: { other: 1 } }, lost: [], rounds: [] })), /expected form/);
  await assert.rejects(fetchRounds(arena([], {}).get, folder(), ["../x"]), /expected form/);
});

test("asks only the arena's kind of address, with GET, and takes only a 200", async () => {
  for (const address of [undefined, "http://abcdefghij.lambda-url.eu-west-2.on.aws", "https://example.org", "https://abcdefghij.lambda-url.eu-west-2.on.aws.example.org"]) assert.throws(() => door(address), /address/);
  const asked = [];
  const ask = async (url, how) => (asked.push([url, how.method, how.redirect]), new Response("{}", { status: asked.length > 1 ? 503 : 200 }));
  const get = door("https://abcdefghij.lambda-url.eu-west-2.on.aws/", ask);
  assert.equal((await get("/rounds")).toString(), "{}");
  assert.deepEqual(asked, [["https://abcdefghij.lambda-url.eu-west-2.on.aws/rounds", "GET", "error"]]);
  await assert.rejects(get("/rounds"), /HTTP 503/);
});

test("brings 25 new rounds beside 25 on file, though the arena lists only its newest 30", async () => {
  const names = Array.from({ length: 50 }, (_, i) => `20270110-1${String(i).padStart(5, "0")}-abc123`);
  const rounds = names.map((name) => roundNamed(name));
  const at = folder();
  rmSync(join(at, `${OLD}.json`));
  for (const file of rounds.slice(0, 25)) writeFileSync(join(at, `${file.round}.json`), JSON.stringify(file));
  const { get, asked } = arena(rounds, { off: { survived: 50 } }, rounds.slice(-30).toReversed());
  assert.deepEqual(await fetchRounds(get, at), { saved: names.slice(25), total: 50 });
  assert.equal(asked.length, 26);
});

test("saves none of more than 30 new rounds until the ones the list no longer holds are named", async () => {
  const names = Array.from({ length: 32 }, (_, i) => `20270111-1${String(i).padStart(5, "0")}-abc123`);
  const rounds = names.map((name) => roundNamed(name));
  const at = folder();
  const { get } = arena(rounds, { off: { survived: 33 } }, rounds.slice(-30).toReversed());
  await assert.rejects(fetchRounds(get, at), /the arena counts 33, the files would be 31/);
  assert.equal(readdirSync(at).length, 2);
  assert.equal((await fetchRounds(get, at, names.slice(0, 2))).total, 33);
});
