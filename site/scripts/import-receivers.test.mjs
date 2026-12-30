import assert from "node:assert/strict";
import { test } from "vitest";
import { HEAD, OFF, SAID, WORKFLOWS, agree, attested, collect, parseLog } from "./import-receivers.mjs";

const line = (words, second = 0, job = "deploy") => `${job}\tUNKNOWN STEP\t2026-12-05T10:00:${String(second).padStart(2, "0")}.5000000Z ${words}`;
const IMAGE = `sha256:${"c".repeat(64)}`;
const RIGHT = [HEAD, "ok   a delivery with a wrong signature: refused", "ok   a delivery without a signature: malformed"];
const log = (said = RIGHT, image = true) => [...(image ? [`The image ${IMAGE} was built and signed by webhook-platform, from main at 3190b2d0a1b2.`] : []), "The stack:", "     nothing to change", "live-receiver now: on, at most 5 at once", ...said].map((words, i) => line(words, i)).join("\n");

test("takes the two answers of the spec, in its order, and whether each was right", () => {
  assert.deepEqual(Object.entries(SAID), [["a delivery with a wrong signature", "refused"], ["a delivery without a signature", "malformed"]]);
  assert.deepEqual(WORKFLOWS, { azure: "live.yml", aws: "live-aws.yml", gcp: "live-gcp.yml" });
  const { checks, image } = parseLog("aws", log());
  assert.equal(image, IMAGE);
  assert.deepEqual(checks.map(({ time, ...check }) => check), [
    { lane: "aws", what: "a delivery with a wrong signature", got: "yes", ok: true },
    { lane: "aws", what: "a delivery without a signature", got: "yes", ok: true },
  ]);
  const wrong = parseLog("gcp", log([HEAD, "FAIL a delivery with a wrong signature: HTTP 200, should be refused", "FAIL a delivery without a signature: no answer, should be malformed"])).checks;
  assert.deepEqual(wrong.map(({ ok, got, wanted }) => [ok, got, wanted]), [[false, "error", "yes"], [false, "error", "yes"]]);
  for (const got of ["HTTP 401, another answer", "HTTP 503", "no answer"]) assert.equal(parseLog("azure", log([HEAD, `FAIL a delivery with a wrong signature: ${got}, should be refused`, RIGHT[2]])).checks[0].ok, false, got);
});

test("keeps nothing of what came, and stops at any other form", () => {
  const instead = (n, words) => log(RIGHT.with(n, words));
  for (const strange of [
    "FAIL a delivery with a wrong signature: {\"result\":\"accepted\"}, should be refused",
    "FAIL a delivery with a wrong signature: HTTP 200 from https://evil.example, should be refused",
    "FAIL a delivery with a wrong signature: refused, should be refused",
    "ok   a delivery with a wrong signature: accepted",
    "ok   a delivery with a wrong signature: refused, should be refused",
    "ok   a delivery with a wrong signature:  refused",
    "FAIL a delivery with a wrong signature: HTTP 200, should be malformed",
    "ok   a delivery without a signature: malformed",
  ]) assert.throws(() => parseLog("aws", instead(1, strange)), /expected form/, strange);
  // Out of order, missing, twice, or without the line before them.
  assert.throws(() => parseLog("aws", log([HEAD, RIGHT[2], RIGHT[1]])), /expected form/);
  assert.throws(() => parseLog("aws", log([HEAD, RIGHT[1]])), /expected form/);
  assert.throws(() => parseLog("aws", log([HEAD, RIGHT[1], RIGHT[2], RIGHT[2]])), /expected form/);
  assert.throws(() => parseLog("aws", log([HEAD, RIGHT[1], "something else", RIGHT[2]])), /expected form/);
  assert.throws(() => parseLog("aws", log(RIGHT.slice(1))), /expected form/);
  assert.throws(() => parseLog("aws", log([...RIGHT, ...RIGHT])), /asked as a stranger twice/);
  assert.throws(() => parseLog("aws", log([...RIGHT, OFF])), /both that it asked and that it did not/);
  assert.throws(() => parseLog("oci", log()), /unknown lane/);
  assert.throws(() => parseLog("aws", `${log()}\n${line(`The image sha256:${"d".repeat(64)} was built and signed by webhook-platform, from main at 3190b2d0a1b2.`, 30)}`), /two images/);
  // Only the job deploy speaks for its receiver: a look, or a line that only looks like one, asks nobody.
  assert.deepEqual(parseLog("aws", RIGHT.map((words, i) => line(words, i, "look")).join("\n")).checks, []);
  assert.deepEqual(parseLog("aws", RIGHT.map((words) => `deploy\tx\t2026-12-05 10:00:00 ${words}`).join("\n")).checks, []);
});

test("says nothing for a receiver that is off, or a deploy that did not ask", () => {
  assert.deepEqual(parseLog("azure", log([OFF])), { checks: [], image: IMAGE });
  assert.deepEqual(parseLog("azure", log([], false)), { checks: [], image: null });
});

test("holds how the job ended to its answers", () => {
  const right = parseLog("aws", log()).checks;
  const wrong = parseLog("aws", log([HEAD, "FAIL a delivery with a wrong signature: HTTP 200, should be refused", RIGHT[2]])).checks;
  assert.deepEqual(agree("aws", { conclusion: "success" }, right), right);
  assert.deepEqual(agree("aws", { conclusion: "failure" }, wrong), wrong);
  assert.deepEqual(agree("aws", { conclusion: "failure" }, []), []);
  assert.throws(() => agree("aws", { conclusion: "success" }, wrong), /ended in another way/);
  assert.throws(() => agree("aws", { conclusion: "failure" }, right), /ended in another way/);
});

test("says that an image is webhook-platform's only where GitHub holds its attestation", () => {
  const asked = [];
  const yes = (...args) => (asked.push(args.join(" ")), "");
  const no = () => {
    throw Object.assign(new Error("no attestation"), { none: true });
  };
  assert.equal(attested(yes, IMAGE), true);
  assert.deepEqual(asked, [`attestation verify oci://ghcr.io/oplf-svg/webhook-platform@${IMAGE} --repo oplf-svg/webhook-platform`]);
  assert.equal(attested(no, IMAGE), false);
  for (const strange of ["sha256:abc", `${IMAGE} --owner x`, `sha512:${"c".repeat(128)}`, ""]) assert.equal(attested(yes, strange), false, strange);
  assert.equal(asked.length, 1);
});

const on = (more) => ({ event: "push", headBranch: "main", attempt: 1, ...more });
test("keeps every attempt on main of each receiver's deploy that asked, with its image once checked, the oldest first", () => {
  const asked = [];
  const ask = (...args) => {
    asked.push(args.join(" "));
    if (args[0] === "attestation") {
      if (args[2].endsWith("c".repeat(64))) return "";
      throw Object.assign(new Error("no"), { none: true });
    }
    if (args[1] === "list") {
      const workflow = args[args.indexOf("--workflow") + 1];
      return JSON.stringify({ "live.yml": [on({ databaseId: 11, number: 1 }), on({ databaseId: 12, number: 2, event: "schedule" }), on({ databaseId: 13, number: 3, headBranch: "x" })], "live-aws.yml": [on({ databaseId: 21, number: 1, attempt: 2 })], "live-gcp.yml": [on({ databaseId: 31, number: 1, event: "workflow_dispatch" })] }[workflow]);
    }
    if (args.includes("--log")) {
      const job = args[args.indexOf("--job") + 1];
      return { 110: log(), 211: log([OFF]), 212: log(RIGHT, true).replace(/c{64}/, "e".repeat(64)), 310: log() }[job];
    }
    const id = args[2];
    const attempt = args[args.indexOf("--attempt") + 1];
    const job = { name: "deploy", conclusion: "success", steps: [1], databaseId: Number(`${id}${id === "21" ? attempt : "0"}`) };
    return JSON.stringify({ headSha: "0123456789", startedAt: `2026-12-05T0${id[0]}:0${attempt}:00Z`, status: "completed", jobs: [{ name: "look", conclusion: "success", steps: [1], databaseId: 9 }, job] });
  };
  const { runs } = collect(ask);
  assert.deepEqual(runs.map(({ workflow, number, attempt, image, checks }) => [workflow, number, attempt, image ?? null, checks.length]), [["live.yml", 1, 1, IMAGE, 2], ["live-aws.yml", 1, 2, null, 2], ["live-gcp.yml", 1, 1, IMAGE, 2]]);
  assert.deepEqual(runs[0].checks.map(({ at }) => at), [0, 1000]);
  // Nothing of the clock, of another branch, or of a look.
  assert.equal(asked.some((one) => / 12 | 13 |--job 9 /.test(one)), false);
  assert.equal(asked.filter((one) => one.startsWith("attestation")).length, 3);
  // What is on file is not asked again; an attempt that asked nothing (the receiver was off) is, as it keeps nothing.
  asked.length = 0;
  assert.equal(collect(ask, runs).runs.length, 3);
  assert.deepEqual(asked.filter((one) => one.includes("--log")).map((one) => one.split(" --job ")[1]), ["211 --log"]);
});
