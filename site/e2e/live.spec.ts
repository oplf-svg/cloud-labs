import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const fixture = (name: string) => JSON.parse(readFileSync(new URL(`../pages/fixtures/github/${name}.json`, import.meta.url), "utf8"));
const RUNS = fixture("runs-2026-12-01");
const FLOWS = fixture("workflows-2026-12-01");
const COPY = JSON.parse(readFileSync(new URL("../pages/src/live/copy.json", import.meta.url), "utf8"));
const NOW = new Date("2026-12-01T15:40:00Z");
/** A run that began after the copy was made: the clock's look of the site, still running. */
const NEW = { id: 99999999999, name: "site", path: ".github/workflows/site.yml", event: "schedule", status: "in_progress", conclusion: null, run_attempt: 1, created_at: "2026-12-01T15:35:00Z", run_started_at: "2026-12-01T15:35:00Z", updated_at: "2026-12-01T15:36:00Z", html_url: "https://example.com/not-this" };

// What GitHub's API sends a browser about itself, read on 1 December 2026.
const CORS = { "access-control-allow-origin": "*", "access-control-expose-headers": "ETag, Link, Location, Retry-After, X-GitHub-OTP, X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Used, X-RateLimit-Resource, X-RateLimit-Reset, X-OAuth-Scopes, X-Accepted-OAuth-Scopes, X-Poll-Interval, X-GitHub-Media-Type, X-GitHub-SSO, X-GitHub-Request-Id, Deprecation, Sunset, Warning" };
type Answer = { status?: number; body?: unknown; headers?: Record<string, string> };
/** Stands in for GitHub's API. Each question about the runs takes the next answer, and the one after the end repeats. */
async function github(page: Page, answers: Answer[]): Promise<string[]> {
  const asked: string[] = [];
  await page.route("https://api.github.com/**", async (route) => {
    const url = new URL(route.request().url());
    asked.push(url.pathname + url.search);
    const answer: Answer = url.pathname.endsWith("/workflows") ? { body: FLOWS } : (answers[Math.min(asked.filter((one) => one.includes("/runs")).length - 1, answers.length - 1)] ?? {});
    await route.fulfill({ status: answer.status ?? 200, headers: { ...CORS, "content-type": "application/json", ...answer.headers }, body: JSON.stringify(answer.body ?? {}) });
  });
  return asked;
}
const runs = (...extra: unknown[]) => ({ ...RUNS, workflow_runs: [...extra, ...RUNS.workflow_runs] });

test("shows the copy and its time without scripts", async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto("http://localhost:4330/live/");
  await expect(page.locator("#live-when")).toHaveText(new RegExp(`^A copy of GitHub's answer from .+ ${COPY.asked.slice(11, 16)} UTC, kept with the site\\.$`));
  await expect(page.locator("noscript p")).toHaveText("Without JavaScript this page shows only the copy, with its time.");
  await expect(page.locator("#live-rows tr")).toHaveCount(30);
  await expect(page.locator("#live-days .day")).toHaveCount(7);
  await expect(page.locator("#live-rows a").first()).toHaveAttribute("href", `https://github.com/oplf-svg/cloud-labs/actions/runs/${COPY.runs[0].id}`);
  await context.close();
});

test("replaces the copy with GitHub's answer, and says when it was asked", async ({ page }) => {
  await page.clock.install({ time: NOW });
  const asked = await github(page, [{ body: runs(NEW) }]);
  await page.goto("/live/");
  await expect(page.locator("#live-when")).toHaveText("GitHub's answer at December 1, 2026, 15:40 UTC.");
  const first = page.locator("#live-rows tr").first();
  await expect(first.locator("th")).toHaveText("site");
  await expect(first.locator(".result")).toHaveText("running");
  await expect(first.locator("a")).toHaveAttribute("href", "https://github.com/oplf-svg/cloud-labs/actions/runs/99999999999");
  await expect(page.locator("#live-days tr", { hasText: "06:41 UTC" }).first()).toContainText("started 8 h 54 min later, running");
  await expect(page.locator("#live-change")).toHaveText("");
  expect(asked).toEqual(["/repos/oplf-svg/cloud-labs/actions/runs?per_page=100", "/repos/oplf-svg/cloud-labs/actions/workflows"]);
});

test("asks again every two minutes, and says aloud only a change of colour", async ({ page }) => {
  await page.clock.install({ time: NOW });
  const red = { ...NEW, status: "completed", conclusion: "failure", updated_at: "2026-12-01T15:41:00Z" };
  const asked = await github(page, [{ body: runs(NEW) }, { body: runs(NEW) }, { body: runs(red) }]);
  await page.goto("/live/");
  await expect(page.locator("#live-when")).toHaveText(/^GitHub's answer at/);
  await page.clock.runFor(2 * 60 * 1000);
  await expect.poll(() => asked.filter((one) => one.includes("/runs")).length).toBe(2);
  await expect(page.locator("#live-change")).toHaveText("");
  await page.clock.runFor(2 * 60 * 1000);
  await expect.poll(() => asked.filter((one) => one.includes("/runs")).length).toBe(3);
  await expect(page.locator("#live-change")).toHaveText("Change: the run of site is red.");
  await expect(page.locator("#live-change")).toHaveAttribute("aria-live", "polite");
  expect(asked.filter((one) => one.includes("/workflows"))).toHaveLength(1);
});

test("keeps the copy when GitHub refuses, and says when it asks again", async ({ page }) => {
  await page.clock.install({ time: NOW });
  const reset = String(Date.parse("2026-12-01T16:05:00Z") / 1000);
  await github(page, [{ status: 403, body: { message: "rate limit <b>exceeded</b>" }, headers: { "x-ratelimit-remaining": "0", "x-ratelimit-reset": reset } }]);
  await page.goto("/live/");
  await expect(page.locator("#live-trouble")).toHaveText("GitHub did not answer: it asks this address to wait. The answer before stays, and the page asks again at 16:05 UTC.");
  await expect(page.locator("#live-when")).toHaveText(/^A copy of GitHub's answer from/);
  await expect(page.locator("#live-rows a").first()).toHaveAttribute("href", `https://github.com/oplf-svg/cloud-labs/actions/runs/${COPY.runs[0].id}`);
  await expect(page.locator("body")).not.toContainText("exceeded");
});

test("waits as long as GitHub asks, and at most an hour", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ status: 429, headers: { "retry-after": "600" } }]);
  await page.goto("/live/");
  await expect(page.locator("#live-trouble")).toHaveText(/asks again at 15:50 UTC\.$/);
  await page.unroute("https://api.github.com/**");
  await github(page, [{ status: 403, headers: { "x-ratelimit-remaining": "0", "x-ratelimit-reset": String(Date.parse("2026-12-02T09:00:00Z") / 1000) } }]);
  await page.clock.runFor(10 * 60 * 1000);
  await expect(page.locator("#live-trouble")).toHaveText(/asks again at 16:50 UTC\.$/);
});

test("takes the end of GitHub's limit only when the limit is what refused", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ status: 403, headers: { "x-ratelimit-remaining": "41", "x-ratelimit-reset": String(Date.parse("2026-12-01T16:30:00Z") / 1000) } }]);
  await page.goto("/live/");
  await expect(page.locator("#live-trouble")).toHaveText(/asks again at 15:42 UTC\.$/);
  await expect(page.locator("#live-trouble")).toHaveAttribute("role", "status");
});

test("keeps nothing of the visitor's: no cookie, nothing stored", async ({ page, context }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ body: runs(NEW) }]);
  await page.goto("/live/");
  await expect(page.locator("#live-when")).toHaveText(/^GitHub's answer at/);
  await page.clock.runFor(2 * 60 * 1000);
  expect(await context.cookies()).toEqual([]);
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie])).toEqual([0, 0, ""]);
  expect(await page.evaluate(async () => (await indexedDB.databases()).length)).toBe(0);
});

test("says so when GitHub's answer cannot be read, or there is no connection", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ body: { workflow_runs: "not a list" } }]);
  await page.goto("/live/");
  await expect(page.locator("#live-trouble")).toHaveText("GitHub did not answer: an answer that the page cannot read. The answer before stays, and the page asks again at 15:42 UTC.");
  await page.unroute("https://api.github.com/**");
  await page.route("https://api.github.com/**", (route) => route.abort());
  await page.clock.runFor(2 * 60 * 1000);
  await expect(page.locator("#live-trouble")).toHaveText(/^GitHub did not answer: no connection\./);
  await page.unroute("https://api.github.com/**");
  await github(page, [{ body: RUNS }]);
  await page.clock.runFor(2 * 60 * 1000);
  await expect(page.locator("#live-when")).toHaveText(/^GitHub's answer at/);
  await expect(page.locator("#live-trouble")).toBeHidden();
  await expect(page.locator("#live-trouble")).toHaveText("");
});

test("gives up on a question after 20 seconds, and never asks twice at once", async ({ page }) => {
  await page.clock.install({ time: NOW });
  let hanging = 0;
  // Never answers.
  await page.route("https://api.github.com/**", (route) => {
    if (route.request().url().includes("/runs")) hanging += 1;
    return new Promise(() => route);
  });
  await page.goto("/live/");
  await expect.poll(() => hanging).toBe(1);
  const visible = (state: "hidden" | "visible") =>
    page.evaluate((state) => {
      Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
  for (let i = 0; i < 3; i += 1) {
    await visible("hidden");
    await visible("visible");
  }
  await page.clock.runFor(15 * 1000);
  await new Promise((done) => setTimeout(done, 1000));
  expect(hanging).toBe(1);
  await page.clock.runFor(6 * 1000);
  await expect(page.locator("#live-trouble")).toHaveText(/^GitHub did not answer: no connection\. .* 15:42 UTC\.$/);
  await new Promise((done) => setTimeout(done, 1000));
  expect(hanging).toBe(1);
  // The next question is due at 15:42. A single jump past it would also pass that question's own 20 seconds, and the page
  // would give it up before the stand-in sees it. So the clock stops just before, and then steps past it while it stands.
  await page.clock.pauseAt(new Date("2026-12-01T15:41:59Z"));
  await new Promise((done) => setTimeout(done, 1000));
  expect(hanging).toBe(1);
  await page.clock.runFor(2 * 1000);
  await expect.poll(() => hanging).toBe(2);
});

test("asks nothing while the tab is hidden", async ({ page }) => {
  await page.clock.install({ time: NOW });
  const asked = await github(page, [{ body: runs(NEW) }]);
  await page.goto("/live/");
  await expect(page.locator("#live-when")).toHaveText(/^GitHub's answer at/);
  const visible = (state: "hidden" | "visible") =>
    page.evaluate((state) => {
      Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
  await visible("hidden");
  await page.clock.runFor(20 * 60 * 1000);
  // Time for a question to arrive, had one been asked.
  await new Promise((done) => setTimeout(done, 1500));
  expect(asked.filter((one) => one.includes("/runs"))).toHaveLength(1);
  await visible("visible");
  await expect.poll(() => asked.filter((one) => one.includes("/runs")).length).toBe(2);
});

test("sets a hostile answer as text, and links only to GitHub's runs", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ body: fixture("runs-hostile") }]);
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => dialogs.push(dialog.message()));
  await page.goto("/live/");
  await expect(page.locator("#live-rows tr")).toHaveCount(5);
  await expect(page.locator("#live-rows img, #live-rows script, #live-rows b")).toHaveCount(0);
  await expect(page.locator("#live-rows tr").first().locator("th")).toHaveText("Other workflow");
  for (const href of await page.locator("#live-rows a, #live-days a").evaluateAll((links) => links.map((link) => (link as HTMLAnchorElement).href))) expect(href).toMatch(/^https:\/\/github\.com\/oplf-svg\/cloud-labs\/actions\/runs\/\d+$/);
  expect(dialogs).toEqual([]);
});

test("is the only page that asks anyone else, and asks only GitHub's API", async ({ page }) => {
  const elsewhere: string[] = [];
  page.on("request", (request) => new URL(request.url()).host !== "localhost:4330" && !request.url().startsWith("data:") && elsewhere.push(`${page.url().replace("http://localhost:4330", "")} ${new URL(request.url()).host}`));
  await github(page, [{ body: RUNS }]);
  for (const path of ["/", "/proof/", "/how/", "/notes/", "/es/live/", "/live/"]) await page.goto(path, { waitUntil: "networkidle" });
  expect([...new Set(elsewhere)].toSorted()).toEqual(["/es/live/ api.github.com", "/live/ api.github.com"]);
});

test("names the clock's times of the workflow files", async ({ page }) => {
  await github(page, [{ status: 500 }]);
  await page.goto("/fr/live/");
  // Times that no answer could know fold into one line, from the first to the last.
  const times = (await page.locator("#live-days td.num").allTextContents()).flatMap((one) => one.replace(" UTC", "").split("–"));
  expect([...new Set(times)].toSorted()).toEqual(["02:17", "04:17", "06:41"]);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("En direct de GitHub");
});

// L1: the page as each copy serves it, at the copy's own address, with GitHub and every receiver stood in.
const PLACES = JSON.parse(readFileSync(new URL("../packages/core/data/places.json", import.meta.url), "utf8")) as Record<"aws" | "azure" | "gcp", string>;
const RECEIVERS = JSON.parse(readFileSync(new URL("../packages/core/data/receivers.json", import.meta.url), "utf8")) as Record<"aws" | "azure" | "gcp", string>;
const LIVE = JSON.parse(readFileSync(new URL("../pages/fixtures/receiver/live.json", import.meta.url), "utf8"));

const BUILT = new URL("../pages/dist/", import.meta.url);
const TYPES: Record<string, string> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".json": "application/json", ".txt": "text/plain; charset=utf-8" };
/** This build's file for an address, from the disk, as a copy would send it, with the copy's own headers. */
async function serve(page: Page, cloud: "aws" | "azure", headers: Record<string, string> = {}): Promise<void> {
  await page.route(`https://${PLACES[cloud]}/**`, async (route) => {
    const path = new URL(route.request().url()).pathname;
    const file = path.endsWith("/") ? `${path}index.html` : path;
    try {
      const body = readFileSync(new URL(`.${file}`, BUILT));
      await route.fulfill({ status: 200, headers: { "content-type": TYPES[file.slice(file.lastIndexOf("."))] ?? "application/octet-stream", ...headers }, body });
    } catch {
      await route.fulfill({ status: 404, body: "" });
    }
  });
}

/** Serves this build at a copy's address, and stands in for every receiver. Each question to a receiver takes the next answer. */
async function copy(page: Page, cloud: "aws" | "azure", answers: Answer[]): Promise<string[]> {
  const asked: string[] = [];
  await serve(page, cloud);
  for (const other of ["aws", "azure", "gcp"] as const) {
    await page.route(`${RECEIVERS[other]}/**`, async (route) => {
      asked.push(`${other} ${new URL(route.request().url()).pathname}`);
      const answer = answers[Math.min(asked.filter((one) => one.startsWith(other)).length - 1, answers.length - 1)] ?? {};
      await route.fulfill({ status: answer.status ?? 200, headers: { "access-control-allow-origin": `https://${PLACES[other]}`, "content-type": "application/json", ...answer.headers }, body: answer.status === 503 ? "" : JSON.stringify(answer.body ?? {}) });
    });
  }
  return asked;
}

for (const cloud of ["azure", "aws"] as const) {
  test(`on the copy on ${cloud}, reads its own receiver every ten seconds, and never the other`, async ({ page }) => {
    await page.clock.install({ time: NOW });
    const gh = await github(page, [{ body: RUNS }]);
    const asked = await copy(page, cloud, [{ body: LIVE }]);
    await page.goto(`https://${PLACES[cloud]}/live/`);
    // The receiver's own time, not the browser's.
    await expect(page.locator("#live-when")).toHaveText("This copy's receiver's answer, as it stood at December 1, 2026, 15:22 UTC.");
    await expect(page.locator("#live-source")).toHaveText(`From this copy's own receiver, ${RECEIVERS[cloud].slice(8)}.`);
    await expect(page.locator("#live-rows tr").first().locator("th")).toHaveText("site");
    await page.clock.runFor(10 * 1000);
    await expect.poll(() => asked.length).toBe(2);
    expect(asked).toEqual([`${cloud} /live.json`, `${cloud} /live.json`]);
    // GitHub only for whether the workflows are on, once.
    expect(gh).toEqual(["/repos/oplf-svg/cloud-labs/actions/workflows"]);
  });
}

// On 3 December 2026 the receivers held only the runs from after their webhooks were added; the nights before had run.
test("says no time before the receiver's oldest run was not started, and judges them again from GitHub when it falls back", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ body: RUNS }]);
  const body = { ...LIVE, runs: [{ ...LIVE.runs[0], run: 46147271999, workflow: "live-aws", event: "push", status: "completed", conclusion: "success" }, ...LIVE.runs] };
  await copy(page, "aws", [{ body }, { status: 503 }]);
  await page.goto(`https://${PLACES.aws}/live/`);
  await expect(page.locator("#live-source")).toHaveText(/^From this copy's own receiver/);
  await expect(page.locator("#live-since")).toHaveText("This copy's receiver knows only the runs that its own cloud heard while it was on; the oldest it holds is from December 1, 2026, 02:17 UTC. The times before that are not judged.");
  await expect(page.locator('#live-days tr[data-kind="not-started"]')).toHaveCount(0);
  await expect(page.locator('#live-days tr[data-kind="unheard"]').first()).toContainText("before the oldest run that this copy's receiver holds");
  await expect(page.locator("#live-rows")).toContainText("live-aws");
  await expect(page.locator("#live-rows")).not.toContainText("a workflow that the page does not know");
  // GitHub holds every run, so from its answer the times are judged as before, and the line about the receiver goes.
  await page.clock.runFor(10 * 1000);
  await expect(page.locator("#live-source")).toHaveText(/^From GitHub's API, because/);
  await expect(page.locator("#live-since")).toBeHidden();
  await expect(page.locator('#live-days tr[data-kind="unheard"]')).toHaveCount(0);
  await expect(page.locator('#live-days tr[data-kind="not-started"]').first()).toBeVisible();
});

test("falls back to GitHub at its own pace when the receiver does not answer, and says so", async ({ page }) => {
  await page.clock.install({ time: NOW });
  const gh = await github(page, [{ body: runs(NEW) }]);
  const asked = await copy(page, "azure", [{ status: 503, headers: { "retry-after": "10" } }, { body: LIVE }]);
  await page.goto(`https://${PLACES.azure}/live/`);
  await expect(page.locator("#live-source")).toHaveText("From GitHub's API, because this copy's receiver did not answer: an answer that the page cannot read.");
  await expect(page.locator("#live-when")).toHaveText("GitHub's answer at December 1, 2026, 15:40 UTC.");
  await expect.poll(() => gh.filter((one) => one.includes("/runs")).length).toBe(1);
  // Resting: ten seconds later nobody is asked.
  await page.clock.runFor(10 * 1000);
  expect(asked).toEqual(["azure /live.json"]);
  // At GitHub's two minutes from the first question, the receiver again, and GitHub's runs not.
  await page.clock.runFor(2 * 60 * 1000 - 10 * 1000);
  await expect(page.locator("#live-source")).toHaveText(/^From this copy's own receiver/);
  await expect.poll(() => asked).toEqual(["azure /live.json", "azure /live.json"]);
  expect(gh.filter((one) => one.includes("/runs"))).toHaveLength(1);
});

test("shows the receiver's answer when GitHub does not answer, and does not ask GitHub every ten seconds for it", async ({ page }) => {
  await page.clock.install({ time: NOW });
  const gh = await github(page, [{ status: 502 }]);
  await page.unroute("https://api.github.com/**");
  await page.route("https://api.github.com/**", (route) => {
    gh.push(new URL(route.request().url()).pathname);
    return route.fulfill({ status: 502, headers: CORS, body: "" });
  });
  const asked = await copy(page, "azure", [{ body: LIVE }]);
  await page.goto(`https://${PLACES.azure}/live/`);
  await expect(page.locator("#live-source")).toHaveText(/^From this copy's own receiver/);
  await expect(page.locator("#live-rows tr").first().locator("th")).toHaveText("site");
  await expect(page.locator("#live-trouble")).toBeHidden();
  // Ten seconds at a time, each ask answered before the next: a longer jump would end a question that is still open.
  for (const n of [2, 3, 4]) {
    await page.clock.runFor(10 * 1000);
    await expect.poll(() => asked.length).toBe(n);
  }
  // GitHub was asked which workflows are on, once per ask at most, and never for the runs.
  expect(gh.filter((one) => one.endsWith("/runs"))).toEqual([]);
});

test("builds a policy that names GitHub and every receiver, and nothing else, for the page's calls", async ({ page }) => {
  await github(page, [{ body: RUNS }]);
  await page.goto("/live/");
  const policy = await page.locator('meta[http-equiv="content-security-policy"]').getAttribute("content");
  const connect = policy!.split(";").map((one) => one.trim()).find((one) => one.startsWith("connect-src"));
  // The arena's two addresses come last, once they are on file.
  const arena = JSON.parse(readFileSync(new URL("../packages/core/data/arena.json", import.meta.url), "utf8")) as { start: string | null; read: string | null };
  expect(connect).toBe(["connect-src 'self' https://api.github.com", RECEIVERS.azure, RECEIVERS.aws, RECEIVERS.gcp, arena.start, arena.read].filter(Boolean).join(" "));
});

test("sets a receiver's hostile answer as text", async ({ page }) => {
  await page.clock.install({ time: NOW });
  await github(page, [{ body: RUNS }]);
  const hostile = { ...LIVE, runs: LIVE.runs.map((run: Record<string, unknown>, i: number) => (i === 0 ? { ...run, workflow: "<img src=x onerror=alert(1)>", event: "<b>x</b>" } : run)) };
  await copy(page, "aws", [{ body: hostile }]);
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => dialogs.push(dialog.message()));
  await page.goto(`https://${PLACES.aws}/live/`);
  await expect(page.locator("#live-rows tr")).toHaveCount(3);
  await expect(page.locator("#live-rows img, #live-rows script, #live-rows b")).toHaveCount(0);
  expect(dialogs).toEqual([]);
});

test("cannot reach the other cloud's receiver from a copy, by the copy's own header", async ({ page }) => {
  // The page's policy names every receiver; the copy on Azure adds its header, which names only its own.
  const azure = JSON.parse(readFileSync(new URL("../deploy/staticwebapp.config.json", import.meta.url), "utf8")).globalHeaders["content-security-policy"];
  await serve(page, "azure", { "content-security-policy": azure });
  const reached: string[] = [];
  await page.route(`${RECEIVERS.aws}/**`, (route) => {
    reached.push(route.request().url());
    return route.fulfill({ status: 200, body: "{}" });
  });
  const blocked = page.waitForEvent("console", (message) => message.text().includes("Content Security Policy") && message.text().includes(RECEIVERS.aws));
  await page.goto(`https://${PLACES.azure}/live/`);
  await page.evaluate((to) => fetch(`${to}/live.json`).catch(() => null), RECEIVERS.aws);
  await blocked;
  expect(reached).toEqual([]);
});
