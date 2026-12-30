import assert from "node:assert/strict";
import { afterEach, test, vi } from "vitest";
import { MOST, Patience } from "./patient.mjs";
import { asker } from "./import-runs.mjs";
import { anybody, jobLog } from "./import-repairs.mjs";
import { attested } from "./import-receivers.mjs";

afterEach(() => vi.unstubAllGlobals());

/** A patience that only counts what it would have waited. */
function quick() {
  const waits = [];
  return { waits, patience: new Patience({ block: (s) => waits.push(s), rest: async (s) => waits.push(s) }) };
}
const total = (waits) => waits.reduce((a, b) => a + b, 0);

/** gh that says these things first, then answers. */
function gh(...bad) {
  const { waits, patience } = quick();
  const asked = [];
  const run = (_, args) => {
    asked.push(args);
    const said = bad.shift();
    if (said === undefined) return "words";
    throw Object.assign(new Error("secret"), typeof said === "string" ? { stderr: said } : said);
  };
  return { ask: asker(run, patience), asked, waits };
}

test("gh: one bad answer passes", () => {
  for (const bad of ["gh: Bad Gateway (HTTP 502)", "failed to get run: HTTP 503: x", "gh: HTTP 429", 'Get "https://api.github.com/x": dial tcp: connect: connection refused', { code: "ETIMEDOUT" }]) {
    const one = gh(bad);
    assert.equal(one.ask("api", "x"), "words", JSON.stringify(bad));
    assert.equal(one.asked.length, 2);
  }
});

test("gh: answers that stay bad end red within the budget, and say the status", () => {
  const one = gh(...Array(20).fill("gh: Bad Gateway (HTTP 502)"));
  assert.throws(() => one.ask("api", "x"), /gh api x: no answer \(HTTP 502\)/);
  assert.throws(() => one.ask("api", "y"), /no answer/);
  assert.ok(total(one.waits) <= MOST);
});

test("gh: a refusal, a missing thing and a missing gh are not asked again", () => {
  for (const bad of ["gh: Not Found (HTTP 404)", "gh: Forbidden (HTTP 403)", "To get started with GitHub CLI, please run: gh auth login", { code: "ENOENT" }]) {
    const one = gh(bad);
    assert.throws(() => one.ask("api", "x"), /no answer/);
    assert.equal(one.asked.length, 1, JSON.stringify(bad));
  }
});

test("an image is not taken for unattested because GitHub did not answer", () => {
  const digest = `sha256:${"a".repeat(64)}`;
  assert.throws(() => attested(gh(...Array(20).fill("HTTP 502: x")).ask, digest), /HTTP 502/);
  for (const none of ["HTTP 404: Not Found (https://api.github.com/repos/o/r/attestations/sha256:00)", "✗ Verification failed", "no attestations found"])
    assert.equal(attested(gh(none).ask, digest), false, none);
  for (const other of ["HTTP 403: Forbidden", "HTTP 404: Not Found (https://ghcr.io/v2/x)", "failed to fetch remote image: error getting credentials", "something new"])
    assert.throws(() => attested(gh(other).ask, digest), /no answer/, other);
});

/** A patience whose clock the questions themselves move on. */
function timed() {
  const at = { now: 0 };
  const patience = new Patience({ block: (s) => (at.now += s), rest: async (s) => (at.now += s), clock: () => at.now });
  return { at, patience };
}

test("a try that ran into its timeout still leaves room for another", async () => {
  const { at, patience } = timed();
  let tried = 0;
  const run = (_, args, { timeout }) => {
    if (++tried > 1) return "words";
    at.now += timeout / 1000;
    throw Object.assign(new Error("late"), { code: "ETIMEDOUT" });
  };
  assert.equal(asker(run, patience)("api", "x"), "words");

  const real = AbortSignal.timeout.bind(AbortSignal);
  let limit;
  const spy = vi.spyOn(AbortSignal, "timeout").mockImplementation((ms) => real((limit = ms)));
  const slow = timed();
  let asked = 0;
  vi.stubGlobal("fetch", async () => {
    if (++asked > 1) return new Response("{}");
    slow.at.now += limit / 1000;
    throw new DOMException("late", "TimeoutError");
  });
  assert.deepEqual(await anybody("/x", slow.patience), {});
  spy.mockRestore();
});

/** fetch that answers with these first, then well. */
function fetched(...bad) {
  const asked = [];
  vi.stubGlobal("fetch", async (url) => {
    asked.push(url);
    const said = bad.shift();
    if (said instanceof Error) throw said;
    return said === undefined ? new Response("{\"a\":1}") : new Response(null, { status: said });
  });
  return asked;
}

test("fetch: one bad answer passes", async () => {
  for (const bad of [502, 429, new TypeError("fetch failed"), new DOMException("late", "TimeoutError")]) {
    const asked = fetched(bad);
    assert.deepEqual(await anybody("/x", quick().patience), { a: 1 });
    assert.equal(asked.length, 2);
  }
});

test("fetch: answers that stay bad end red within the budget, and a refusal is asked once", async () => {
  for (const [bad, words] of [[502, /answered 502 to \/x/], [new TypeError("fetch failed"), /no answer to \/x/]]) {
    const { waits, patience } = quick();
    fetched(...Array(20).fill(bad));
    await assert.rejects(anybody("/x", patience), words);
    assert.ok(total(waits) <= MOST);
  }
  for (const code of [403, 404]) {
    const asked = fetched(code, code);
    await assert.rejects(anybody("/x", quick().patience), new RegExp(`answered ${code}`));
    assert.equal(asked.length, 1);
  }
});

test("a log: a bad answer from GitHub or from the store passes", async () => {
  const asked = [];
  const said = [502, 302, 503, 200];
  vi.stubGlobal("fetch", async (url) => {
    asked.push(url);
    const status = said.shift();
    return new Response(status === 200 ? "words" : null, { status, headers: status === 302 ? { location: "https://logs.example/1" } : {} });
  });
  assert.equal(await jobLog(7, "t", quick().patience), "words");
  assert.equal(asked.length, 4);
});

test("fetch: Retry-After is waited, and one beyond the minute ends it at once", async () => {
  for (const [after, waited, tries] of [["20", [20], 2], ["3600", [], 1]]) {
    const { waits, patience } = quick();
    let asked = 0;
    vi.stubGlobal("fetch", async () => (++asked > 1 ? new Response("{}") : new Response(null, { status: 429, headers: { "retry-after": after } })));
    const answer = anybody("/x", patience);
    if (tries > 1) await answer;
    else await assert.rejects(answer, /429/);
    assert.deepEqual([waits, asked], [waited, tries]);
  }
});
