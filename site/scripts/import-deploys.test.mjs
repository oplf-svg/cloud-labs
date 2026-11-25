import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import { SAID, agree, collect, parseLog } from "./import-deploys.mjs";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const RIGHT = ["32 addresses with the bytes that were built: all", "each with its own type: all", "headers that protect visitors: all", "cookies: none", "sign-in pages: none", "an address that does not exist: 404 and its page", "a page without its last slash: moved there", "a visit without TLS: moved to TLS", "something sent to it: refused"];
const line = (job, words, second = 0) => `${job}\tUNKNOWN STEP\t2026-11-27T10:00:${String(second).padStart(2, "0")}.5000000Z ${words}`;
const log = (cloud, change = (said) => said) => ["The stack:", "     nothing to change", "32 files were uploaded.", `https://example.com/`].map((said) => line(`deploy-${cloud}`, said)).concat(change(RIGHT).map((said, i) => line(`deploy-${cloud}`, /^(?:ok  |FAIL) /.test(said) ? said : `ok   ${said}`, i))).join("\n");
const without = (n) => (said) => said.toSpliced(n, 1);
const instead = (n, words) => (said) => said.with(n, words);

test("takes the nine sentences, and whether each was right", () => {
  const checks = parseLog(log("azure"));
  assert.equal(checks.length, 9);
  assert.deepEqual(checks[0], { at: 0, lane: "azure", what: "32 addresses with the bytes that were built", got: "yes", ok: true });
  assert.deepEqual(checks.map(({ at }) => at), [0, 1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000]);
  assert.deepEqual(parseLog(`${log("azure")}\n${log("aws")}`).map(({ lane }) => lane).toSorted(), [...Array(9).fill("aws"), ...Array(9).fill("azure")]);
});

test("the sentences are those of deploy.py", () => {
  const said = [...read("deploy/deploy.py").matchAll(/^ +yield f?"([^"]+)", "([^"]+)"/gm)].map(([, what, wanted]) => [what.replace("{len(pages)}", "\\d{1,4}"), wanted]);
  assert.deepEqual(Object.fromEntries(said), SAID);
  assert.equal(said.length, 9);
});

test("keeps that something was wrong, and not a letter of what came", () => {
  const checks = parseLog(log("aws", instead(2, "FAIL headers that protect visitors: not x-frame-options, <b>hello</b>, should be all")));
  assert.deepEqual(checks[2], { at: 2000, lane: "aws", what: "headers that protect visitors", got: "error", ok: false });
  assert.doesNotMatch(JSON.stringify(checks), /frame|hello/);
});

test("says nothing for a deploy that stopped before it asked, or left the copy off", () => {
  assert.deepEqual(parseLog(line("deploy-azure", "Stopped. Not deployed, because of the night run: nightly destroy has never run on schedule.")), []);
  assert.deepEqual(parseLog(line("deploy-aws", "The distribution is off until it is on the free plan, so nothing is public yet. See site/README.md.")), []);
  // A look asks nobody, whatever it prints.
  assert.deepEqual(parseLog(line("look-azure", "ok   cookies: none")), []);
});

test("stops at anything that is not one of the sentences, or is said twice or not at all", () => {
  for (let n = 0; n < RIGHT.length; n += 1) {
    assert.throws(() => parseLog(log("azure", without(n))), /did not say each/, RIGHT[n]);
    assert.throws(() => parseLog(log("azure", (said) => [...said, said[n]])), /did not say each/, RIGHT[n]);
    assert.throws(() => parseLog(log("azure", instead(n, RIGHT[n].replace(/: .*$/, ": something else")))), /expected form/, RIGHT[n]);
    assert.throws(() => parseLog(log("azure", instead(n, `FAIL ${RIGHT[n]}`))), /expected form/, RIGHT[n]);
    assert.throws(() => parseLog(log("azure", instead(n, `FAIL ${RIGHT[n]}, should be ${RIGHT[n].split(": ")[1]}`))), /expected form/, RIGHT[n]);
  }
  for (const strange of ["ok   a new sentence: all", "ok   cookies: none, should be none", "FAIL cookies: 3, should be 3", "ok   99999 addresses with the bytes that were built: all", "ok   cookies\u200b: none", "FAIL cookies: 3, should be some", "ok   cookies of others: none", "ok   no cookies: none"]) {
    assert.throws(() => parseLog(log("azure", instead(3, strange))), /expected form/, strange);
    assert.throws(() => parseLog(`${log("azure")}\n${line("deploy-azure", strange)}`), /expected form/, strange);
  }
  assert.throws(() => parseLog(log("nowhere")), /unknown lane/);
});

test("a job that ended in another way than its answers say stops the import", () => {
  const good = parseLog(log("azure"));
  const bad = parseLog(log("azure", instead(3, "FAIL cookies: 2, should be none")));
  const ended = (conclusion) => [{ name: "deploy-azure", conclusion }, { name: "look-azure", conclusion: "success" }];
  agree(ended("success"), good);
  agree(ended("failure"), bad);
  agree(ended("failure"), []);
  for (const [jobs, checks] of [[ended("failure"), good], [ended("success"), bad], [ended("cancelled"), good], [[], good]]) assert.throws(() => agree(jobs, checks), /ended in another way/);
});

test("keeps every attempt that asked, the oldest run first, and none of the clock or a pull request", () => {
  const asked = [];
  const ask = (...args) => {
    asked.push(args.join(" "));
    if (args[1] === "list") return JSON.stringify([{ databaseId: 90, number: 9, attempt: 2, event: "workflow_dispatch" }, { databaseId: 80, number: 8, attempt: 1, event: "schedule" }, { databaseId: 70, number: 7, attempt: 1, event: "push" }, { databaseId: 60, number: 6, attempt: 1, event: "push" }, { databaseId: 50, number: 5, attempt: 1, event: "push" }, { databaseId: 40, number: 4, attempt: 1, event: "pull_request" }]);
    const [id, attempt] = [args[2], Number(args[args.indexOf("--attempt") + 1])];
    if (args.includes("--log")) return id === "70" ? line("deploy-azure", "Stopped. Not deployed, because of the night run: x.") : attempt === 1 ? log("azure", instead(0, "FAIL 32 addresses with the bytes that were built: not /, should be all")) : `${log("azure")}\n${log("aws")}`;
    const jobs = id === "50" ? [{ name: "deploy-azure", conclusion: "failure" }] : id === "60" ? [{ name: "look-azure", conclusion: "failure" }, { name: "deploy-azure", conclusion: "skipped" }] : id === "70" ? [{ name: "deploy-azure", conclusion: "failure" }] : [{ name: "deploy-azure", conclusion: attempt === 1 ? "failure" : "success" }, { name: "deploy-aws", conclusion: attempt === 1 ? "cancelled" : "success" }];
    return JSON.stringify({ headSha: "0123456789", startedAt: `2026-11-27T1${attempt}:00:00Z`, status: "completed", jobs });
  };
  const { runs } = collect(ask);
  assert.deepEqual(runs.map(({ number, attempt, url, checks }) => [number, attempt, url.slice(-13), checks.length, checks.filter(({ ok }) => !ok).length]), [[5, 1, "50/attempts/1", 9, 1], [9, 1, "90/attempts/1", 9, 1], [9, 2, "90/attempts/2", 18, 0]]);
  assert.equal(asked.some((one) => /view (?:40|80)/.test(one) || (one.includes("view 60") && one.includes("--log"))), false);
});

test("has only deploys on file that pass the same rules", () => {
  const { runs } = JSON.parse(read("packages/core/data/deploys.json"));
  for (const { url, date, checks } of runs) {
    assert.match(url, /^https:\/\/github\.com\/oplf-svg\/cloud-labs\/actions\/runs\/\d+\/attempts\/\d+$/);
    assert.match(date, /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
    assert.ok(checks.length > 0 && checks.length % 9 === 0);
  }
});
