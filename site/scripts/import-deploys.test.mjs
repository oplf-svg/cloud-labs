import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import { asked } from "../pages/src/text/recordings.ts";
import { ANSWERS, OWN_ANSWERS, UNSAID } from "../pages/src/text/runs.ts";
import { WORDS } from "../pages/src/text/recordings.ts";
import { BEFORE, NONE, OFF, OWN, PREVIEWS, SAID, VISITED, agree, collect, hostsOf, parseLog, wantedOn } from "./import-deploys.mjs";
import { BROKE_OFF } from "./import-runs.mjs";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const RIGHT = ["32 addresses with the bytes that were built: all", "each with its own type: all", "headers that protect visitors: all", "cookies: none", "sign-in pages: none", "an address that does not exist: 404 and its page", "a page without its last slash: moved there", "a visit without TLS: moved to TLS", "something sent to it: refused"];
const line = (job, words, second = 0) => `${job}\tUNKNOWN STEP\t2026-11-27T10:00:${String(second).padStart(2, "0")}.5000000Z ${words}`;
const log = (cloud, change = (said) => said, job = `deploy-${cloud}`) => ["The stack:", "     nothing to change", "32 files were uploaded.", `https://example.com/`].map((said) => line(job, said)).concat(change(RIGHT).map((said, i) => line(job, /^(?:ok  |FAIL) /.test(said) ? said : `ok   ${said}`, i))).join("\n");
// Google's copy: what visitors get is checked by the step to the live channel, and it ignores what is sent to it.
const IGNORED = (said) => said.map((one) => one.replace("something sent to it: refused", "something sent to it: ignored"));
const google = (change = (said) => said, job = "release-gcp") => log("gcp", (said) => change(IGNORED(said)), job);
const without = (n) => (said) => said.toSpliced(n, 1);
const instead = (n, words) => (said) => said.with(n, words);

test("takes the nine sentences, and whether each was right", () => {
  const checks = parseLog(log("azure"));
  assert.equal(checks.length, 9);
  assert.deepEqual(checks[0], { at: 0, lane: "azure", what: "32 addresses with the bytes that were built", got: "yes", ok: true });
  assert.deepEqual(checks.map(({ at }) => at), [0, 1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000]);
  assert.deepEqual(parseLog(`${log("azure")}\n${log("aws")}`).map(({ lane }) => lane).toSorted(), [...Array(9).fill("aws"), ...Array(9).fill("azure")]);
});

test("the site shows the same sentences and answers, and knows the lines that no run said", () => {
  assert.deepEqual(ANSWERS, SAID);
  assert.deepEqual(OWN_ANSWERS, OWN);
  assert.deepEqual([UNSAID.ended, UNSAID.none], [BROKE_OFF, NONE]);
  // As shown: Google's copy with its own answer, the others with theirs.
  const sent = { at: 0, what: "something sent to it", got: "yes", ok: true };
  assert.deepEqual(["gcp", "aws", "azure"].map((lane) => asked({ ...sent, lane }, WORDS.en).text), ["something sent to it: ignored", "something sent to it: refused", "something sent to it: refused"]);
});

test("the sentences are those of deploy.py", () => {
  const said = [...read("deploy/deploy.py").matchAll(/^ +yield f?"([^"]+)", "([^"]+)"/gm)].map(([, what, wanted]) => [what.replace("{len(pages)}", "\\d{1,4}"), wanted]);
  // Google's copy cannot refuse what is sent to it, and says so in a sentence of its own, which only its lane wants.
  const ignored = said.filter(([what, wanted]) => what === "something sent to it" && wanted === "ignored");
  assert.deepEqual(ignored, [["something sent to it", "ignored"]]);
  assert.deepEqual(OWN, { gcp: Object.fromEntries(ignored) });
  assert.deepEqual(["aws", "azure", "gcp"].map((lane) => wantedOn(lane, "something sent to it")), ["refused", "refused", "ignored"]);
  assert.match(read("deploy/deploy.py"), /^WRITES = \{"aws": "refused", "azure": "refused", "gcp": "ignored"\}$/m);
  assert.deepEqual(Object.fromEntries(said.filter((one) => !ignored.includes(one))), SAID);
  assert.equal(said.length, 10);
});

test("keeps that something was wrong, and not a letter of what came", () => {
  const checks = parseLog(log("aws", instead(2, "FAIL headers that protect visitors: not x-frame-options, <b>hello</b>, should be all")));
  assert.deepEqual(checks[2], { at: 2000, lane: "aws", what: "headers that protect visitors", got: "error", ok: false, wanted: "yes" });
  assert.doesNotMatch(JSON.stringify(checks), /frame|hello/);
});

test("what it says when it changed nothing, or left the copy off, stands in deploy.py", () => {
  const source = read("deploy/deploy.py");
  for (const text of [...BEFORE, OFF]) assert.ok(source.includes(text), text);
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

test("passes over Google's deploy to the preview channel, and takes its step to the live one", () => {
  assert.deepEqual([PREVIEWS, VISITED], [["deploy-gcp"], { aws: "deploy-aws", azure: "deploy-azure", gcp: "release-gcp" }]);
  assert.match(read("deploy/deploy.py"), /^CHANNEL, CHANNEL_TTL = "preview", "86400s"$/m);
  // The jobs as site.yml names them: the preview's runs deploy.py apply gcp, the live one's apply gcp live.
  const site = read("../.github/workflows/site.yml");
  assert.match(site, /^  deploy-gcp:\n(?:    .*\n|\n)*?      - run: python3 site\/deploy\/deploy\.py apply gcp\n/m);
  assert.match(site, /^  release-gcp:\n(?:    .*\n|\n)*?      - run: python3 site\/deploy\/deploy\.py apply gcp live\n/m);
  const preview = google((said) => said.map((one) => one.replace("cookies: none", "cookies: 3, should be none")), "deploy-gcp");
  assert.deepEqual(parseLog(`${log("azure")}\n${preview}`), parseLog(log("azure")));
  assert.deepEqual(hostsOf(`${line("deploy-gcp", "https://oplf-cloud-labs--preview-a1b2c3d4.web.app/")}\n${line("deploy-aws", "https://d1.cloudfront.net/")}`), { aws: "d1.cloudfront.net" });
  // The live step: its nine sentences, with "ignored" where the others want "refused", and its address.
  const live = parseLog(google());
  assert.deepEqual([live.length, live.every((check) => check.lane === "gcp" && check.ok)], [9, true]);
  assert.deepEqual(hostsOf(line("release-gcp", "https://oplf-cloud-labs.web.app/")), { gcp: "oplf-cloud-labs.web.app" });
  assert.deepEqual(parseLog(google((said) => said.with(8, "FAIL something sent to it: POST / HTTP 405, should be ignored")))[8], { at: 8000, lane: "gcp", what: "something sent to it", got: "error", ok: false, wanted: "yes" });
  // Google's copy cannot say "refused", and the others cannot say "ignored".
  assert.throws(() => parseLog(log("gcp", (said) => said, "release-gcp")), /expected form/);
  assert.throws(() => parseLog(google((said) => said, "deploy-aws")), /expected form/);
  // A job of no copy, or a step to live on a cloud that has none, stops the import.
  for (const job of ["release-aws", "release-azure", "deploy-oci", "release-oci"]) assert.throws(() => parseLog(line(job, "ok   cookies: none")), /unknown lane/, job);
  assert.throws(() => hostsOf(line("release-aws", "https://d1.cloudfront.net/")), /unknown lane aws/);
  // How the step to live ended counts, never how the preview ended.
  const jobs = [{ name: "deploy-gcp", conclusion: "success", steps: [1], databaseId: 0 }, { name: "release-gcp", conclusion: "failure", steps: [1], databaseId: 0 }];
  const stopped = line("release-gcp", "Stopped. Google refused to release the version on the live channel: PERMISSION_DENIED.");
  assert.deepEqual(agree(jobs, parseLog(stopped), stopped), [wrong("gcp")]);
  // One that stopped before it released anything changed nothing: a preview that has ended, or holds another run's version.
  for (const before of ["Stopped. The preview channel has ended, a day after its deploy. Run all jobs again.", "Stopped. Google refused to say what is on the preview channel: PERMISSION_DENIED.", "Stopped. The preview channel shows a version of another deploy. Run all jobs again, so that someone can look at it.", "Stopped. The version on the preview channel holds other files than were looked at: 1 missing (/files.txt), 0 more, 0 with other bytes. Run all jobs again."]) assert.deepEqual(agree(jobs, [], line("release-gcp", before)), [], before);
  assert.deepEqual(agree(jobs.with(1, { ...jobs[1], conclusion: "success" }), live, google()), live);
  assert.deepEqual(agree(jobs.slice(0, 1), [], preview), []);
  // Only the live step's log is fetched: the preview's is never asked for.
  const asked = [];
  const ask = (...args) => {
    asked.push(args.join(" "));
    if (args[1] === "list") return JSON.stringify([on({ databaseId: 70, number: 7 })]);
    if (args.includes("--log")) return args[args.indexOf("--job") + 1] === "2" ? google() : "";
    return JSON.stringify({ headSha: "0123456789", startedAt: "2026-12-05T10:00:00Z", status: "completed", jobs: [{ name: "deploy-gcp", conclusion: "success", steps: [1], databaseId: 1 }, { name: "release-gcp", conclusion: "success", steps: [1], databaseId: 2 }] });
  };
  const [run] = collect(ask).runs;
  assert.deepEqual([run.hosts, run.checks.length, run.checks.every((check) => check.lane === "gcp" && check.ok)], [{ gcp: "example.com" }, 9, true]);
  assert.deepEqual(asked.filter((one) => one.includes("--log")).map((one) => one.split(" --job ")[1]), ["2 --log"]);
});

const job = (cloud, conclusion, steps = [1]) => ({ name: `deploy-${cloud}`, conclusion, steps, databaseId: 0 });
const none = (lane, more) => ({ at: 0, lane, what: "0 addresses with the bytes that were built", ...more });
const wrong = (lane) => none(lane, { got: "error", ok: false, wanted: "yes" });

test("a deploy that ended in the middle, or that nobody asked about, is wrong", () => {
  const of = (conclusion, text) => agree([job("azure", conclusion)], parseLog(text), text);
  const good = log("azure"), bad = log("azure", instead(3, "FAIL cookies: 2, should be none"));
  assert.deepEqual(of("success", good), parseLog(good));
  assert.deepEqual(of("failure", bad), parseLog(bad));
  for (const conclusion of ["failure", "cancelled", "timed_out"]) {
    for (const text of ["", line("deploy-azure", "Stopped. The upload failed."), line("deploy-azure", "Stopped. What visitors get is not what was built."), line("deploy-azure", "Stopped by KeyError.")]) assert.deepEqual(of(conclusion, text), [wrong("azure")], `${conclusion} ${text}`);
    // It says itself that it stopped before anything was changed.
    for (const text of BEFORE) assert.deepEqual(of(conclusion, line("deploy-azure", `Stopped. ${text}x`)), [], text);
  }
  // That of another job, or in the middle of a line, is not its own.
  for (const text of [line("look-azure", `Stopped. ${BEFORE[0]}`), line("deploy-aws", `Stopped. ${BEFORE[0]}`), line("deploy-azure", `it said: Stopped. ${BEFORE[0]}`)]) assert.deepEqual(of("failure", text), [wrong("azure")], text);
  // A copy that is off shows nothing, and takes back what was shown before.
  assert.deepEqual(of("success", line("deploy-azure", `${OFF} See site/README.md.`)), [none("azure", { got: "nothing there", ok: true })]);
  // Nobody approved it, so it never began.
  for (const one of [[], [job("azure", "cancelled", [])], [job("azure", "skipped", [])]]) assert.deepEqual(agree(one, [], ""), []);
  // A person who has seen Google's preview may refuse the live step: then that job fails without a step, and nothing changed.
  for (const conclusion of ["failure", "timed_out"]) assert.deepEqual(agree([{ name: "release-gcp", conclusion, steps: [], databaseId: 0 }], [], ""), [], conclusion);
  // What cannot be stops the import.
  for (const [one, text] of [[[job("azure", "success")], bad], [[job("azure", "success")], `${bad}\n${line("deploy-azure", OFF)}`], [[job("azure", "success")], ""], [[job("azure", "failure")], good], [[job("azure", "cancelled")], good], [[], good], [[job("azure", "cancelled", [])], good], [[job("azure", "failure", [])], good]]) assert.throws(() => agree(one, parseLog(text), text), /ended in another way|never began/, JSON.stringify(one));
});

const on = (more) => ({ event: "push", headBranch: "main", attempt: 1, ...more });
test("keeps every attempt on main that did something, the oldest run first, and none of the clock or a pull request", () => {
  const asked = [];
  const ask = (...args) => {
    asked.push(args.join(" "));
    if (args[1] === "list") return JSON.stringify([on({ databaseId: 90, number: 9, attempt: 2, event: "workflow_dispatch" }), on({ databaseId: 80, number: 8, event: "schedule" }), on({ databaseId: 70, number: 7 }), on({ databaseId: 60, number: 6 }), on({ databaseId: 50, number: 5 }), on({ databaseId: 40, number: 4, event: "pull_request" }), on({ databaseId: 30, number: 3, headBranch: "other" }), on({ databaseId: 20, number: 2 })]);
    // The log of a job: its number holds the run, the attempt and the cloud.
    const [, id, attempt, cloud] = args.includes("--log") ? /^(\d\d)(\d)(\d)$/.exec(args[args.indexOf("--job") + 1]) : [null, args[2], args[args.indexOf("--attempt") + 1], "0"];
    if (args.includes("--log")) return id === "70" ? line("deploy-azure", "Stopped. Not deployed, because of the night run: x.") : id === "50" ? line("deploy-azure", "Stopped. The upload failed.") : attempt === "1" ? log("azure", instead(0, "FAIL 32 addresses with the bytes that were built: not /, should be all")) : log(cloud === "0" ? "azure" : "aws");
    const list = { 70: [job("azure", "failure")], 60: [{ name: "look-azure", conclusion: "failure", steps: [1] }, { name: "build", conclusion: "success", steps: [1] }, job("azure", "skipped", [])], 50: [job("azure", "failure"), job("aws", "cancelled", [])], 20: [job("azure", "failure")] }[id];
    return JSON.stringify({ headSha: "0123456789", startedAt: `2026-11-27T1${attempt}:00:00Z`, status: id === "20" ? "in_progress" : "completed", jobs: (list ?? [job("azure", attempt === "1" ? "failure" : "success"), job("aws", attempt === "1" ? "cancelled" : "success", attempt === "1" ? [] : [1])]).map((one) => ({ ...one, databaseId: one.name.startsWith("look-") ? 999 : Number(`${id}${attempt}${one.name.endsWith("aws") ? 1 : 0}`) })) });
  };
  const { runs, repo, workflow } = collect(ask);
  assert.deepEqual([repo, workflow], ["oplf-svg/cloud-labs", "site.yml"]);
  assert.deepEqual(runs.map(({ number, attempt, url, checks }) => [number, attempt, url.slice(-13), checks.length, checks.filter(({ ok }) => !ok).length]), [[5, 1, "50/attempts/1", 1, 1], [9, 1, "90/attempts/1", 9, 1], [9, 2, "90/attempts/2", 18, 0]]);
  assert.equal(asked[0], "run list --repo oplf-svg/cloud-labs --workflow site.yml --branch main --limit 200 --json databaseId,number,attempt,event,headBranch");
  for (const one of asked.slice(1)) assert.match(one, /^run view (?:(?:20|50|60|70|90) --repo oplf-svg\/cloud-labs --attempt \d --json headSha,startedAt,status,jobs|--repo oplf-svg\/cloud-labs --job \d+ --log)$/);
  // No log of a run that has not ended or only looked, and none of a deploy that never began: GitHub has none.
  assert.equal(asked.some((one) => /--job (?:20\d\d|60\d\d|999) /.test(one) || /--job (?:501|901)1 /.test(one)), false);
  // A red job with nothing but right answers cannot be, and is not passed over.
  const strange = (...args) => (args.includes("--json") && args[1] === "view" ? JSON.stringify({ ...JSON.parse(ask(...args)), jobs: [job("azure", "failure")] }) : args.includes("--log") ? log("azure") : ask(...args));
  assert.throws(() => collect(strange), /ended in another way/);
  // What is on file stays, also if GitHub has it no more.
  const old = [{ number: 1, attempt: 1, hosts: {} }, { number: 9, attempt: 1, hosts: {} }];
  asked.length = 0;
  assert.deepEqual(collect(ask, old).runs.map(({ number, attempt }) => [number, attempt]), [[1, 1], [5, 1], [9, 1], [9, 2]]);
  assert.equal(asked.some((one) => one.includes("view 90") && one.includes("--attempt 1 ")), false);
  // Each says where it put the site, as far as its log says so.
  assert.deepEqual(collect(ask).runs.map(({ hosts }) => hosts), [{}, { azure: "example.com" }, { aws: "example.com", azure: "example.com" }]);
  // One on file from before the addresses were kept is asked again and replaced, in its place; one that GitHub has no more stays.
  asked.length = 0;
  const again = collect(ask, [{ number: 1, attempt: 1 }, { number: 9, attempt: 2, checks: [] }]).runs;
  assert.deepEqual(again.map(({ number, attempt, hosts, checks }) => [number, attempt, hosts, checks?.length]), [[1, 1, undefined, undefined], [5, 1, {}, 1], [9, 1, { azure: "example.com" }, 9], [9, 2, { aws: "example.com", azure: "example.com" }, 18]]);
  assert.equal(asked.some((one) => one.includes("view 90") && one.includes("--attempt 2 ")), true);
});

test("takes the address that each deploy names, and nothing that only looks like one", () => {
  const at = (lane, words) => line(`deploy-${lane}`, words);
  assert.deepEqual(hostsOf([at("azure", "https://a-b.1.example.net/"), at("aws", "https://d1.cloudfront.net/"), at("aws", "https://d1.cloudfront.net/")].join("\n")), { aws: "d1.cloudfront.net", azure: "a-b.1.example.net" });
  assert.deepEqual(hostsOf([at("aws", "see https://d1.cloudfront.net/"), at("aws", "https://d1.cloudfront.net/x"), at("aws", "https://D1.cloudfront.net/"), `look-aws\tx\t2026-11-27T10:00:00.5Z https://d1.cloudfront.net/`, "https://d1.cloudfront.net/"].join("\n")), {});
  assert.throws(() => hostsOf([at("aws", "https://d1.cloudfront.net/"), at("aws", "https://d2.cloudfront.net/")].join("\n")), /two addresses/);
  assert.throws(() => hostsOf(at("oci", "https://x.example/")), /unknown lane/);
  assert.equal(NONE, UNSAID.none);
});

test("has only deploys on file that pass the same rules", () => {
  const { runs } = JSON.parse(read("packages/core/data/deploys.json"));
  for (const { url, date, hosts, checks } of runs) {
    assert.deepEqual(Object.keys(hosts).filter((lane) => !checks.some((check) => check.lane === lane)), [], url);
    assert.match(url, /^https:\/\/github\.com\/oplf-svg\/cloud-labs\/actions\/runs\/\d+\/attempts\/\d+$/);
    assert.match(date, /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
    assert.ok(Date.parse(date) < Date.now(), date);
    for (const { what, got, ok } of checks) assert.deepEqual([Object.keys(SAID).some((sentence) => new RegExp(`^(?:${sentence})$`).test(what)), ok ? ["yes", "nothing there"].includes(got) : got === "error"], [true, true], what);
  }
});
