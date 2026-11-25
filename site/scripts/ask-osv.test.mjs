import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "vitest";
import { KNOWN, main } from "./ask-osv.mjs";

const folder = mkdtempSync(join(tmpdir(), "ask-osv-"));
const write = (name, value) => (writeFileSync(join(folder, name), JSON.stringify(value)), join(folder, name));
const plain = Object.fromEntries(Array.from({ length: 700 }, (_, i) => [`node_modules/p${i}`, { version: `1.0.${i}` }]));
const LOCK = { packages: { "": {}, "packages/core": {}, "node_modules/@recorder/core": { link: true }, ...plain, "node_modules/a/node_modules/glob": { version: "13.0.7" }, "node_modules/b/node_modules/glob": { version: "13.0.7" } } };
const GLOB = { id: "GHSA-3g3m-2fjr-6pw4", package: "glob", until: "2026-12-31", why: "looked at" };
const ATTACK = { vulns: [{ id: "MAL-2025-46974" }] };

async function go({ lock = LOCK, list = [GLOB], today = "2026-11-25", named = {}, known = ATTACK, change = (x) => x } = {}) {
  const said = [], sent = [];
  const send = async (some) => {
    sent.push(some.length);
    return change(some.map(({ name, version }) => (name === KNOWN.name && version === KNOWN.version ? known : named[name] ? { vulns: named[name].map((id) => ({ id })) } : {})));
  };
  const code = await main([write("lock.json", lock), write("list.json", list)], today, send, (line) => said.push(line));
  return { code, said: said.join("\n"), sent };
}

test("asks about every version once, and goes on when there is nothing new", async () => {
  const { code, said, sent } = await go({ named: { glob: [GLOB.id] } });
  assert.deepEqual([code, sent], [0, [500, 202]]);
  assert.equal(said, "looked at glob 13.0.7: GHSA-3g3m-2fjr-6pw4\n701 package versions: 0 new, 1 looked at");
});

test("stops at anything new, whatever kind it is", async () => {
  for (const id of ["MAL-2026-1234", "GHSA-aaaa-bbbb-cccc", "CVE-2026-1234"]) {
    const { code, said } = await go({ named: { p650: [id] } });
    assert.equal(code, 1);
    assert.match(said, new RegExp(`^NEW       p650 1\\.0\\.650: ${id}$`, "m"));
  }
});

test("what was looked at holds for that package, with a reason, until its last day", async () => {
  assert.equal((await go({ named: { p1: [GLOB.id] } })).code, 1);
  assert.equal((await go({ named: { glob: [GLOB.id, "GHSA-aaaa-bbbb-cccc"] } })).code, 1);
  assert.equal((await go({ named: { glob: [GLOB.id] }, today: "2026-12-31" })).code, 0);
  assert.equal((await go({ named: { glob: [GLOB.id] }, today: "2027-01-01" })).code, 1);
  assert.equal((await go({ named: { glob: [GLOB.id] }, list: [{ ...GLOB, why: "" }] })).code, 1);
});

test("silence is no answer", async () => {
  for (const known of [{}, { vulns: [{ id: "GHSA-4x49-vf9v-38px" }] }]) {
    const { code, said } = await go({ known });
    assert.deepEqual([code, said], [1, "Not answered, so nothing is built: OSV does not know an attack that it has to know"]);
  }
  for (const change of [(list) => list.slice(1), () => undefined, (list) => [...list, {}], () => { throw new Error("OSV answered HTTP 503"); }, (list) => list.map((one) => ({ ...one, next_page_token: "x" })), (list) => list.map(() => ({ vulns: [{ id: "MAL-2025-46974\u001b[2K ::error::" }] }))]) {
    const { code, said } = await go({ change });
    assert.equal(code, 1);
    assert.match(said, /^Not answered, so nothing is built: [A-Za-z0-9 ]+$/);
  }
});

test("stops at a list that is not the site's", async () => {
  for (const lock of [{}, { packages: { "node_modules/a": { version: "1.0.0" } } }, { packages: { ...LOCK.packages, "node_modules/x": { version: "git+ssh://x" } } }, { packages: { ...LOCK.packages, "node_modules/x y": { version: "1.0.0" } } }, { packages: { ...LOCK.packages, "node_modules/x": {} } }]) assert.equal((await go({ lock })).code, 1);
});

test("does not forget the known attack if it is one of ours", async () => {
  const { code, said } = await go({ lock: { packages: { ...LOCK.packages, "node_modules/debug": { version: "4.4.2" } } } });
  assert.equal(code, 1);
  assert.match(said, /^NEW       debug 4\.4\.2: MAL-2025-46974$/m);
});
