import { readFileSync, readdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { OWNER } from "../pages/src/text/owner.ts";
import { TYPED } from "../pages/test/typed.ts";
import { isEasyToUse } from "../scripts/ease.ts";

/** The real rounds of the arena, newest first. Its page is there only if there is one. */
const ROUNDS = readdirSync(new URL("../evidence/arena/", import.meta.url)).filter((name) => name.endsWith(".json")).toSorted().reverse();
/** The notes that were built. Their text cannot be imported here: it reads JSON the way only the build does. */
const NOTES = readdirSync(new URL("../pages/dist/notes/", import.meta.url), { withFileTypes: true }).filter((one) => one.isDirectory()).map(({ name }) => `/notes/${name}/`);
const PATHS = ["/", "/at-a-glance/", "/proof/", "/notes/", ...NOTES, "/how/", "/live/", "/who/", "/hands-off/", ...(ROUNDS.length > 0 ? ["/arena/"] : [])];
// /live/ asks GitHub; here it gets a recorded answer instead.
const ANSWER = readFileSync(new URL("../pages/fixtures/github/runs-2026-12-01.json", import.meta.url), "utf8");
const PREFIXES = { en: "", es: "/es", fr: "/fr" };

/** Every page says whose it is, where a person sees it, and leads to the page about that in its own language. */
async function saysWhose(page: Page, prefix: string): Promise<void> {
  const author = page.getByRole("banner").locator("a[rel=author]");
  await expect(author).toHaveCount(1);
  await expect(author).toBeVisible();
  await expect(author).toHaveText(OWNER.name);
  await expect(author).toHaveAttribute("href", `${prefix}/who/`);
  await expect(page.locator("meta[name=author]")).toHaveAttribute("content", OWNER.name);
  await expect(page).toHaveTitle(new RegExp(` · ${OWNER.name}$`));
  await expect(page.getByRole("contentinfo").getByRole("link", { name: OWNER.name })).toHaveAttribute("href", `${prefix}/who/`);
}

/** French stands on the page as it is printed, also where a page puts two texts together. What the test itself said is in English. */
async function isPrintedFrench(page: Page): Promise<void> {
  const texts = await page.evaluate(() => {
    const found = [document.title, document.querySelector("meta[name=description]")!.getAttribute("content")!];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) if (!node.parentElement!.closest("script, style, code, .said, :not(html)[lang]")) found.push(node.textContent!);
    for (const element of document.querySelectorAll("[aria-label]")) if (!element.closest(":not(html)[lang]")) found.push(element.getAttribute("aria-label")!);
    return found;
  });
  expect(texts).toContain("Comment c’est fait");
  expect(texts.filter((text) => TYPED.test(text))).toEqual([]);
}

async function noViolations(page: Page): Promise<void> {
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    // The dark page is the same page in other colours, so only those are looked at again.
    const axe = new AxeBuilder({ page });
    const { violations } = await (scheme === "light" ? axe : axe.withRules(["color-contrast", "link-in-text-block"])).analyze();
    expect(violations.map((violation) => `${scheme}: ${violation.id} ${violation.nodes.map((node) => node.html).slice(0, 2)}`)).toEqual([]);
  }
}

/** Nothing wider than the window. The gutter kept for the scrollbar can make the page narrower than the window, never wider. */
async function nothingTooWide(page: Page): Promise<void> {
  for (const width of [320, 375, 768, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${width}`).toBeLessThanOrEqual(0);
  }
}

for (const [lang, prefix] of Object.entries(PREFIXES)) {
  for (const path of PATHS) {
    test(`${prefix}${path}`, async ({ page }) => {
      const problems: string[] = [];
      page.on("console", (message) => ["error", "warning"].includes(message.type()) && problems.push(message.text()));
      page.on("pageerror", (error) => problems.push(error.message));
      await page.route("https://api.github.com/**", (route) => route.fulfill({ headers: { "access-control-allow-origin": "*", "content-type": "application/json" }, body: route.request().url().includes("/workflows") ? '{"workflows":[]}' : ANSWER }));
      await page.emulateMedia({ reducedMotion: "reduce" });
      await page.goto(prefix + path);
      await expect(page.locator("html")).toHaveAttribute("lang", lang);
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expect(page.locator(`link[rel=alternate]`)).toHaveCount(3);
      await saysWhose(page, prefix);
      await nothingTooWide(page);
      await isEasyToUse(page);
      // Then with every door open: what is closed is not seen by these two. All that shows before still does.
      const doors = await page.evaluate(() => { const all = [...document.querySelectorAll("details")]; for (const door of all) door.open = true; return all.length; });
      // /proof/ has 15,000 elements behind its doors, and that takes a while.
      if (doors > 0) { test.slow(); await nothingTooWide(page); }
      await noViolations(page);
      expect(problems).toEqual([]);
    });
  }
}

test("the page for an address that is not there is as easy to use", async ({ page }) => {
  await page.goto("/404.html");
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await isEasyToUse(page);
});

test("every link inside the site leads somewhere", async ({ page, request }) => {
  const seen = new Set<string>();
  const waiting = ["/", "/es/", "/fr/"];
  for (let path = waiting.shift(); path; path = waiting.shift()) {
    if (seen.has(path)) continue;
    seen.add(path);
    expect((await request.get(path)).status(), path).toBe(200);
    // Files are no pages.
    if (!path.endsWith("/")) continue;
    await page.goto(path);
    await saysWhose(page, /^\/(?:es|fr)(?=\/)/.exec(path)?.[0] ?? "");
    if (path === "/fr/") await expect(page.locator(".rec")).toBeVisible();
    if (path.startsWith("/fr/")) await isPrintedFrench(page);
    for (const href of await page.locator("a[href^='/']").evaluateAll((links) => links.map((link) => new URL((link as HTMLAnchorElement).href).pathname))) waiting.push(href);
  }
  // Twelve pages, in three languages, the file for machines and the licences of what others wrote.
  // And the arena's page with the file of each round.
  expect(seen.size).toBe(38 + (ROUNDS.length > 0 ? 3 + ROUNDS.length : 0));
  expect([...seen].filter((path) => !path.endsWith("/")).toSorted()).toEqual([...ROUNDS.toReversed().map((name) => `/arena/${name}`), "/builds/third-party.txt", "/status.json"]);
});

test("serves the licences of what others wrote beside the builds", async ({ request }) => {
  const served = await request.get("/builds/third-party.txt");
  expect(served.status()).toBe(200);
  expect(served.headers()["content-type"]).toMatch(/^text\/plain/);
  const text = await served.text();
  for (const name of ["react", "react-dom", "@angular/core", "rxjs", "@fontsource-variable/atkinson-hyperlegible-next"]) expect(text).toMatch(new RegExp(`^${name} \\d+\\.\\d+\\.\\d+$`, "m"));
  for (const build of ["react", "angular"]) expect((await (await request.get(`/builds/${build}/main.js`)).text()).split("\n")[0]).toBe("/*! Licences of what others wrote: /builds/third-party.txt */");
});

test("shows the claims behind one door", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: /^Security/ }).click();
  await expect(page).toHaveURL(/\/proof\/\?for=security$/);
  await expect(page.getByRole("button", { name: "Security" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-doors]:visible")).toHaveCount(14);
  for (const claim of await page.locator("[data-doors]:visible").all()) expect(await claim.getAttribute("data-doors")).toContain("security");
  await page.getByRole("button", { name: "AI", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Proven", exact: true })).toBeHidden();
  await page.getByRole("button", { name: "Everyone" }).click();
  await expect(page.locator("[data-doors]:visible")).toHaveCount(33);
  await expect(page).toHaveURL(/\/proof\/$/);
});

test("opens with the first real run, and says what its red mark was", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".trace path:not(.rest)")).toHaveCount(21);
  await expect(page.locator(".trace .k-wrong")).toHaveCount(1);
  for (const prefix of Object.values(PREFIXES)) {
    await page.goto(`${prefix}/`);
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      const [link, box] = await Promise.all([page.locator(".flag a").boundingBox(), page.locator(".flags").boundingBox()]);
      expect(link!.y + link!.height, `${prefix} ${width}`).toBeLessThanOrEqual(box!.y + box!.height);
      expect(link!.x, `${prefix} ${width}`).toBeGreaterThanOrEqual(0);
    }
  }
  await page.goto("/");
  await page.getByRole("link", { name: "A real run: what was its red mark?" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("The check that proved nothing");
});

test("keeps the failed run on the list", async ({ page }) => {
  await page.goto("/proof/");
  const on = (file: string): unknown[] => JSON.parse(readFileSync(new URL(`../packages/core/data/${file}.json`, import.meta.url), "utf8")).runs;
  // One summary for each run, and one for the fold that holds all but the five newest on file.
  const runs = on("runs").length + on("deploys").length;
  await expect(page.locator("#runs details:not(.older) > summary")).toHaveCount(runs);
  await expect(page.locator("#runs > details:not(.older)")).toHaveCount(Math.min(5, runs));
  const older = page.locator("#runs details.older");
  await expect(older.locator("> details")).toHaveCount(Math.max(0, runs - 5));
  await expect(older.locator("> summary")).toHaveText(`${runs - 5} older runs`);
  await older.locator("> summary").click();
  const first = older.locator("> details").first();
  await expect(first.locator("summary")).toContainText("21 checks, 1 wrong answer");
  await first.locator("summary").click();
  await expect(first.locator("tr", { hasText: "read the state of webhook-platform" })).toContainText("Let in, but it should be refused");
});

test("says where the copies of the site are, and where each lists its files", async ({ page }) => {
  const byCloud = JSON.parse(readFileSync(new URL("../packages/core/data/places.json", import.meta.url), "utf8")) as Record<string, string>;
  const places = Object.values(byCloud);
  // Each copy that is on also answers by its own name under the domain, with the same bytes.
  const domain = JSON.parse(readFileSync(new URL("../packages/core/data/domain.json", import.meta.url), "utf8")) as { domain: string; copies: Record<string, string> };
  const names = Object.keys(byCloud).filter((id) => byCloud[id] !== "off" && domain.copies[id]).map((id) => `${domain.copies[id]}.${domain.domain}`);
  expect(names).toEqual(["aws.oplf.dev", "azure.oplf.dev", "gcp.oplf.dev"]);
  for (const prefix of Object.values(PREFIXES)) {
    await page.goto(`${prefix}/how/`);
    const part = page.locator("section[aria-labelledby=places]");
    await expect(part.getByRole("listitem")).toHaveCount(places.length + names.length);
    const links = await part.getByRole("link").evaluateAll((all) => all.map((one) => one.getAttribute("href")));
    expect(links).toEqual([...places.filter((host) => host !== "off"), ...names].flatMap((host) => [`https://${host}${prefix}/`, `https://${host}/files.txt`]));
    // Not the pages' own address until the domain itself serves them.
    await expect(page.locator("link[rel=canonical]")).toHaveCount(0);
    await expect(page.locator("section[aria-labelledby=front] tbody tr")).toHaveCount(7);
    await expect(page.getByRole("contentinfo").locator(`a[href="${prefix}/how/#places"]`)).toBeVisible();
  }
});

test("says what each claim does not cover, and where its evidence is", async ({ page }) => {
  await page.goto("/proof/");
  await expect(page.locator("#no-borrowing .limit")).toHaveText("Limit: On Azure it does not know the other identities, so it cannot even try.");
  await expect(page.locator("#no-borrowing .where")).toHaveText("Passed on AWS and Google Cloud. Not yet on Azure.");
  await expect(page.locator("#no-borrowing .proof a").first()).toHaveAttribute("href", /^https:\/\/github\.com\/oplf-svg\/cloud-labs\/actions\/runs\/\d+(?:\/attempts\/\d+)?$/);
  expect(await page.locator(".claims .limit").count()).toBeGreaterThan(8);
  expect(await page.locator(".claims .proof a").count()).toBeGreaterThan(30);
});

test("says what is the owner's and what is Claude's", async ({ page }) => {
  for (const prefix of Object.values(PREFIXES)) {
    await page.goto(`${prefix}/who/`);
    await expect(page.locator("main").getByRole("heading", { level: 2 })).toHaveCount(4);
    await expect(page.locator("main").getByRole("listitem")).toHaveCount(13);
    await expect(page.locator("main").getByRole("link")).toHaveCount(5);
    for (const item of await page.locator("main").getByRole("listitem").all()) await expect(item).toBeVisible();
  }
});

test("works without scripts", async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto("http://localhost:4330/proof/");
  await expect(page.locator("[data-doors]:visible")).toHaveCount(33);
  await expect(page.locator("#doors")).toBeHidden();
  await page.goto("http://localhost:4330/");
  await expect(page.locator("noscript p")).toHaveText(/^The recorder needs JavaScript/);
  await expect(page.locator("noscript p")).toBeVisible();
  await expect(page.locator("#builds")).toBeHidden();
  await context.close();
});

test("loads nothing from anywhere else, and sets no cookies", async ({ page, context }) => {
  const elsewhere: string[] = [];
  page.on("request", (request) => new URL(request.url()).host !== "localhost:4330" && !request.url().startsWith("data:") && elsewhere.push(request.url()));
  // /live/ asks GitHub, and live.spec.ts tests that.
  for (const path of PATHS.filter((one) => one !== "/live/")) await page.goto(path, { waitUntil: "networkidle" });
  expect(elsewhere).toEqual([]);
  expect(await context.cookies()).toEqual([]);
});

for (const prefix of Object.values(PREFIXES)) {
  test(`says nothing to machines that a person cannot see, ${prefix}/`, async ({ page, request }) => {
    await page.route("https://api.github.com/**", (route) => route.fulfill({ headers: { "access-control-allow-origin": "*", "content-type": "application/json" }, body: route.request().url().includes("/workflows") ? '{"workflows":[]}' : ANSWER }));
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: 1280, height: 900 });
    for (const path of PATHS) {
      const html = await (await request.get(prefix + path)).text();
      expect(html, "comments").not.toContain("<!--");
      expect(html, "invisible or reordering characters").not.toMatch(/[\u00AD\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF\u{E0000}-\u{E0FFF}]/u);
      await page.goto(prefix + path);
      if (path === "/") await expect(page.locator(".rec")).toBeVisible();
      // Who won is seen at the end of the round.
      if (path === "/arena/") await page.locator("#arena-place").fill((await page.locator("#arena-place").getAttribute("max"))!);
      const unseen = await page.evaluate(() => {
        const found: string[] = [];
        // A picture drawn twice, of which the page shows the one that its room allows (A1): the one not shown may say only
        // the very words of the one shown, laid out otherwise.
        const words = (svg: Element) => [...svg.querySelectorAll("text")].flatMap((text) => text.textContent!.split(/\s+/).filter(Boolean)).toSorted().join(" ");
        const twins = [...document.querySelectorAll("svg[data-twin]")].filter((svg) => !svg.checkVisibility());
        for (const svg of twins) {
          const shown = document.getElementById(svg.getAttribute("data-twin")!);
          if (!shown?.checkVisibility() || shown.getAttribute("data-twin") !== svg.id || words(shown) !== words(svg)) found.push(`${svg.id}, not the words of its twin`);
        }
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          const text = node.textContent!.trim();
          const element = node.parentElement!;
          // A person can open a list, and the link that skips the menu appears as soon as it is reached.
          if (!text || element.closest("script, noscript, details:not([open]) > :not(summary), option, .skip") || twins.some((svg) => svg.contains(element))) continue;
          const box = element.getBoundingClientRect();
          const style = getComputedStyle(element);
          const visible = element.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && box.width > 1 && box.height > 1 && box.right > 0 && box.left < innerWidth;
          if (!visible || parseFloat(style.fontSize) < 12) found.push(text);
        }
        return found;
      });
      expect(unseen).toEqual([]);
      const labels = await page.locator("[aria-label], [title], [alt]").evaluateAll((all) => all.map((one) => `${one.getAttribute("aria-label") ?? ""}${one.getAttribute("title") ?? ""}${one.getAttribute("alt") ?? ""}`));
      for (const label of labels) expect(label.length, label).toBeLessThan(80);
    }
  });
}

test("says nothing in the file for machines that does not stand on a page", async ({ page, request }) => {
  const answer = await request.get("/status.json");
  expect(answer.headers()["content-type"]).toMatch(/^application\/json/);
  const file = (await answer.json()) as { as_of: string; claims: { id: string; project: string; stage: string; on: string[]; failed: string[]; not_yet: string[]; title: Record<string, string> }[]; clouds: { id: string; name: string }[]; night: { jobs: string[]; repo: string; workflow: string } };
  expect(file.claims.length).toBeGreaterThan(20);
  for (const [lang, prefix] of Object.entries(PREFIXES)) {
    await page.goto(`${prefix}/proof/`);
    await expect(page.locator("main")).toContainText(file.as_of);
    for (const text of [file.night.repo, file.night.workflow, file.night.jobs.join(", ")]) await expect(page.locator("main code", { hasText: text }).first()).toBeVisible();
    for (const { id, project, stage, on, failed, not_yet, title } of file.claims) {
      const row = page.locator(`li[id="${id}"]`);
      await expect(row.locator(".text")).toHaveText(title[lang]!);
      await expect(row.locator(".proof > code")).toHaveText(project);
      await expect(page.locator(`section:has(li[id="${id}"]) h2 .status`)).toHaveClass(`status ${stage}`);
      const where = (await row.locator(".where").allTextContents()).join(" ");
      for (const { id: cloud, name } of file.clouds) expect(where.includes(name), `${id}: ${name}`).toBe(stage !== "planned" && [...on, ...failed, ...not_yet].includes(cloud));
    }
  }
});

test("refuses scripts that are not the site's own", async ({ page }) => {
  await page.goto("/");
  const blocked = page.waitForEvent("console", (message) => message.text().includes("Content Security Policy"));
  await page.evaluate(() => {
    const script = document.createElement("script");
    script.textContent = "document.title = 'taken over'";
    document.body.append(script);
  });
  await blocked;
  await expect(page).not.toHaveTitle("taken over");
});

test("says so when a page does not exist", async ({ page }) => {
  const response = await page.goto("/nowhere/");
  expect(response?.status()).toBe(404);
  await saysWhose(page, "");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("This page isn't here");
  await expect(page.locator("main p[lang=fr]")).toContainText("Cette page n’est pas ici");
  expect(await page.locator("main p[lang=fr]").textContent()).not.toMatch(TYPED);
});

test("/proof/ 1: counts each stage, links to each claim, quotes the lines it stands on, and says what changed", async ({ page, request }) => {
  const file = (await (await request.get("/status.json")).json()) as { claims: { id: string; stage: string }[] };
  for (const prefix of Object.values(PREFIXES)) {
    await page.goto(`${prefix}/proof/`);
    // The count at each stage: as many as there are claims at it, and a link to its part of the page.
    const counts = page.locator(".tally-counts a");
    await expect(counts).toHaveCount(4);
    let total = 0;
    for (const stage of ["proven", "shown", "rehearsed", "planned"]) {
      const link = page.locator(`.tally-counts a[href="#status-${stage}"]`);
      const n = Number((await link.textContent())!.match(/(\d+)\s*$/)![1]);
      expect(n, stage).toBe(file.claims.filter((one) => one.stage === stage).length);
      await expect(page.locator(`#status-${stage}`)).toHaveCount(1);
      total += n;
    }
    expect(total).toBe(file.claims.length);
    expect(await page.locator(".tally-bar rect").evaluateAll((all) => all.reduce((sum, one) => sum + Number(one.getAttribute("width")), 0))).toBe(file.claims.length);
    await expect(page.locator(".tally-bar")).toHaveAttribute("aria-hidden", "true");
    // What changed: a heading with a day, and either the claims that moved, each a link to itself, or a sentence that none did.
    const changed = page.locator("section.changed");
    await expect(changed.locator("h2")).toHaveCount(1);
    for (const link of await changed.locator("li a").all()) await expect(page.locator((await link.getAttribute("href"))!)).toHaveCount(1);
    // What moved comes first; the claim follows whole, with its own full stop, and after it at most the notes on a cloud whose
    // copy is counted later, each a sentence of its own.
    for (const item of await changed.locator("li").all()) {
      const text = (await item.textContent())!;
      const claim = (await item.locator("a").textContent())!;
      const notes = (await item.locator("span.counted").allTextContents()).map((note) => ` ${note}`).join("");
      expect(text.endsWith(claim + notes), text).toBe(true);
      for (const note of await item.locator("span.counted").allTextContents()) expect(note, note).toMatch(/^\p{Lu}.*\.$/u);
      expect(text, text).not.toMatch(/\.\s*[:;,]/);
    }
    // A link to each claim, to itself.
    for (const { id } of file.claims) await expect(page.locator(`li[id="${id}"] a.anchor`)).toHaveAttribute("href", `#${id}`);
    // The lines: folded, and where a run shows the claim, every quoted line is there with its answer.
    const lines = page.locator("li[id] details.lines");
    expect(await lines.count()).toBeGreaterThan(3);
    const first = lines.first();
    await first.locator("summary").click();
    const quoted = first.locator("li");
    const n = Number((await first.locator("summary").textContent())!.match(/\d+/)![0]);
    await expect(quoted).toHaveCount(n);
    for (const line of await quoted.all()) await expect(line.locator("span[class^='k-']")).toHaveCount(1);
  }
});

test("/proof/: lists what is on it before the first of it, and nothing that a door has hidden", async ({ page }) => {
  const list = page.locator(".page-head nav.contents");
  const listed = () => list.locator("a:visible").evaluateAll((all) => all.map((one) => one.getAttribute("href")));
  const headings = () => page.locator("main h2:visible").evaluateAll((all) => all.map((one) => `#${one.id}`));
  for (const prefix of Object.values(PREFIXES)) {
    await page.goto(`${prefix}/proof/`);
    await expect(list.locator("a")).toHaveCount(7);
    expect(await listed()).toEqual(await headings());
    // Each says what its heading says.
    for (const link of await list.locator("a").all()) await expect(link).toHaveText((await page.locator((await link.getAttribute("href"))!).textContent())!);
  }
  let hidden = 0;
  for (const chip of await page.locator("#doors button").all()) {
    await chip.click();
    const now = await listed();
    expect(now).toEqual(await headings());
    hidden += 7 - now.length;
  }
  expect(hidden).toBeGreaterThan(0);
});

test("/proof/ 4: dates the evidence of each kind, and warns only when a date is more than seven days old", async ({ browser }) => {
  const DAY = 24 * 60 * 60 * 1000;
  for (const prefix of Object.values(PREFIXES)) {
    const look = await browser.newContext({ javaScriptEnabled: false });
    const plain = await look.newPage();
    await plain.goto(`http://localhost:4330${prefix}/proof/`);
    const kinds = plain.locator("section.as-of li");
    await expect(kinds).toHaveCount(3);
    const dates = (await plain.locator("section.as-of time[data-as-of]").evaluateAll((all) => all.map((one) => one.getAttribute("datetime")!))).map((date) => Date.parse(date));
    expect(dates.length).toBeGreaterThanOrEqual(2);
    for (const date of dates) expect(Number.isNaN(date)).toBe(false);
    // Without the script: the dates alone, never a warning.
    await expect(plain.locator("#stale")).toHaveCount(0);
    await expect(plain.locator(".stale-mark")).toHaveCount(0);
    await expect(plain.locator("section.as-of .quiet-text")).toBeVisible();
    await look.close();
    for (const [now, old] of [[Math.min(...dates) + DAY, 0], [Math.max(...dates) + 8 * DAY, dates.length]] as const) {
      const context = await browser.newContext();
      const page = await context.newPage();
      await page.clock.install({ time: now });
      await page.goto(`http://localhost:4330${prefix}/proof/`);
      await expect(page.locator("section.as-of time + .stale-mark")).toHaveCount(old);
      for (const mark of await page.locator(".stale-mark").all()) await expect(mark).toBeVisible();
      await expect(page.locator("#stale")).toHaveCount(old > 0 ? 1 : 0);
      if (old > 0) await expect(page.locator("#stale")).toBeVisible();
      await context.close();
    }
  }
});

test("colours B: each cloud is named in its colour on /at-a-glance/, /proof/ and /live/, light and dark", async ({ page }) => {
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    for (const prefix of Object.values(PREFIXES)) {
      await page.goto(`${prefix}/at-a-glance/`);
      const accent = (cloud: string) => page.evaluate((id) => getComputedStyle(document.documentElement).getPropertyValue(`--${id}`).trim(), cloud);
      // The built CSS may shorten a colour (#ff9900 to #f90).
      const rgb = (hex: string) => { const long = hex.length === 4 ? `#${[...hex.slice(1)].map((c) => c + c).join("")}` : hex; return `rgb(${[1, 3, 5].map((i) => parseInt(long.slice(i, i + 2), 16)).join(", ")})`; };
      for (const cloud of ["aws", "azure", "gcp"]) {
        const links = page.locator(`.glance-live a[data-cloud="${cloud}"]`);
        // A copy of the site, its /live/, and its receiver: Google's row is there since its receiver went live.
        await expect(links).toHaveCount(3);
        for (const link of await links.all()) await expect(link).toHaveCSS("color", rgb(await accent(cloud)));
      }
      await page.goto(`${prefix}/proof/`);
      await expect(page.locator("#stop-not-started .limit .cloud-name")).toHaveCount(3);
      expect(await page.locator("#stop-not-started .limit .cloud-name").evaluateAll((all) => all.map((one) => one.getAttribute("data-cloud")))).toEqual(["aws", "azure", "gcp"]);
      await expect(page.locator("#stop-not-started .limit .cloud-name[data-cloud=gcp]")).toHaveCSS("color", rgb(await accent("gcp")));
      await page.goto(`${prefix}/live/`);
      expect(await page.locator("table.receivers .cloud-name").count()).toBeGreaterThanOrEqual(2);
    }
  }
});

test("/hands-off/: every number above zero is a link, rehearsals stand apart, and /proof/ leads there", async ({ page }) => {
  const file = JSON.parse(readFileSync(new URL("../evidence/repairs.json", import.meta.url), "utf8")) as { entries: { row: string }[] };
  const rehearsals = file.entries.filter(({ row }) => row === "rehearsal").length;
  for (const prefix of Object.values(PREFIXES)) {
    await page.goto(`${prefix}/proof/`);
    await page.locator(`.page-head a[href="${prefix}/hands-off/"]`).click();
    const rows = page.locator("table.repairs tbody tr[data-row]:has(td[data-column])");
    await expect(rows).toHaveCount(4);
    let seen = 0;
    for (const cell of await page.locator("table.repairs td[data-column]").all()) {
      const number = Number(await cell.innerText());
      await expect(cell.locator("a")).toHaveCount(number === 0 ? 0 : 1);
      if (number > 0) await expect(cell.locator("a")).toHaveAttribute("href", /^#behind$|^https:\/\/github\.com\/oplf-svg\/cloud-labs\/(?:issues|actions\/runs)\//);
      if ((await cell.getAttribute("data-column")) === "seen") seen += number;
    }
    // No rehearsal is in the table's numbers.
    expect(seen).toBe(file.entries.length - rehearsals);
    await expect(page.locator("#rehearsed > li")).toHaveCount(rehearsals);
  }
});

// A link to a place jumps before the site's own letters have arrived. Once they have, the lines above break anew.
// Chrome keeps the place by itself until the page has loaded, so the first test holds also without the site's script:
// it says what a reader gets, and cannot tell who did it. The others say that the script never pulls a reader back.
test.describe("a link to a place", () => {
  test.use({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true });

  /** Opens a link to a place while the letters are held back, and gives how to let them come. */
  async function open(page: Page) {
    let arrive = () => {};
    const held = new Promise<void>((resolve) => (arrive = resolve));
    await page.route("**/*.woff2", async (route) => (await held, route.continue()));
    await page.goto("/es/at-a-glance/#standing", { waitUntil: "domcontentloaded" });
    const top = () => page.locator("#standing").evaluate((element) => Math.round(element.getBoundingClientRect().top));
    await expect.poll(top).toBe(16);
    const settled = async () => {
      arrive();
      await page.evaluate(() => document.fonts.ready.then(() => new Promise((shown) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(shown))))));
    };
    return { top, settled };
  }

  test("stands at the place that a link names, also when the letters arrive after the jump", async ({ page }) => {
    const { top, settled } = await open(page);
    await settled();
    await expect.poll(top).toBe(16);
  });

  // A scrollbar that is dragged, a screen reader and a search in the page move the window and send no key, wheel or touch.
  for (const [how, move] of [["with the wheel", (page: Page) => page.mouse.wheel(0, -300)], ["in a way that sends the page no input", (page: Page) => page.evaluate(() => scrollBy(0, -300))]] as const) {
    test(`leaves a reader where they went ${how}, while the letters were still coming`, async ({ page }) => {
      const { top, settled } = await open(page);
      await move(page);
      await expect.poll(top).toBeGreaterThan(200);
      await settled();
      expect(await top()).toBeGreaterThan(150);
    });
  }

  // A browser that does not hold on to a place lets it move when the lines above break anew. Chrome does, so here it is
  // switched off, the letters' arrival is in the test's hand, and a new line above the place stands for their breaking.
  for (const early of [false, true]) {
    test(`goes to the place again when it has moved${early ? ", also before the news of the jump has come" : ""}`, async ({ page }) => {
      await page.addInitScript((early) => {
        const held = new Promise<void>((resolve) => Object.assign(window, { arrive: resolve }));
        Object.defineProperty(document.fonts, "ready", { get: () => held });
        const shift = () => {
          document.documentElement.style.overflowAnchor = "none";
          const line = document.createElement("div");
          line.style.height = "100px";
          document.getElementById("standing")!.before(line);
        };
        Object.assign(window, { shift });
        if (!early) return;
        // The browser holds on to the place until the page has loaded. So the news of the jump is kept from the site until
        // then, and told after the lines have broken anew.
        let told = false;
        const keep = (event: Event) => (told ? undefined : event.stopImmediatePropagation());
        addEventListener("scroll", keep, { capture: true });
        addEventListener("load", () => requestAnimationFrame(() => requestAnimationFrame(() => {
          shift();
          told = true;
          dispatchEvent(new Event("scroll"));
        })));
      }, early);
      // No letters come at all, so nothing but the new line moves the place.
      await page.route("**/*.woff2", (route) => route.abort());
      await page.goto("/es/at-a-glance/#standing");
      const top = () => page.locator("#standing").evaluate((element) => Math.round(element.getBoundingClientRect().top));
      if (!early) {
        await expect.poll(top).toBe(16);
        await page.evaluate(() => new Promise((shown) => requestAnimationFrame(() => requestAnimationFrame(shown))));
        await page.evaluate(() => (window as unknown as { shift: () => void }).shift());
      }
      await expect.poll(top).toBeGreaterThan(100);
      await page.evaluate(() => (window as unknown as { arrive: () => void }).arrive());
      await expect.poll(top).toBe(16);
    });
  }

  test("leaves a reader where the browser puts them on the way back", async ({ page }) => {
    await page.goto("/es/at-a-glance/#standing");
    await page.evaluate(() => document.fonts.ready);
    await page.mouse.wheel(0, -300);
    await expect.poll(() => page.locator("#standing").evaluate((element) => element.getBoundingClientRect().top)).toBeGreaterThan(200);
    const stood = await page.evaluate(() => scrollY);
    await page.goto("/es/how/");
    await page.goBack();
    await page.evaluate(() => document.fonts.ready);
    await expect.poll(() => page.evaluate((before) => Math.abs(scrollY - before), stood)).toBeLessThan(100);
  });

  test("leaves a reader where the browser puts them on a reload", async ({ page }) => {
    await page.goto("/es/at-a-glance/#standing");
    await page.evaluate(() => scrollBy(0, -300));
    const stood = await page.evaluate(() => scrollY);
    await page.reload();
    await page.evaluate(() => document.fonts.ready);
    await expect.poll(() => page.evaluate((before) => Math.abs(scrollY - before), stood)).toBeLessThan(100);
  });
});
