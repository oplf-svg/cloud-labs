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
  await expect(page.locator("#live-rows tr").first().locator("th")).toHaveText("a workflow that the page does not know");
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
  const times = await page.locator("#live-days td.num").allTextContents();
  expect([...new Set(times)].toSorted()).toEqual(["02:17 UTC", "04:17 UTC", "06:41 UTC"]);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("En direct de GitHub");
});
