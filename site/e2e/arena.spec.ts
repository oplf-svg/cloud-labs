import { readFileSync, readdirSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { ATTACKS } from "../pages/src/arena/record.ts";
import { ARENA } from "../pages/src/text/arena.ts";
import { TYPED } from "../pages/test/typed.ts";
import { isEasyToUse } from "../scripts/ease.ts";

// The page about the arena, with the made-up rounds of the tests (pages/fixtures/arena).
const PREFIXES = { en: "", es: "/es", fr: "/fr" };
const EN = ARENA.en;
const raw = (name: string) => JSON.parse(readFileSync(new URL(`../pages/fixtures/arena/${name}.json`, import.meta.url), "utf8"));

async function choose(page: Page, name: string): Promise<void> {
  const one = page.locator(`#arena-choose input[value="${name}"]`);
  // The one that is on the stage already is not asked for again.
  if (!(await one.isChecked())) {
    const answer = page.waitForResponse(`**/arena/${name}.json`);
    await one.check();
    await answer;
  }
  await expect(page.locator("#arena-file")).toHaveAttribute("href", `/arena/${name}.json`);
}
/** Puts the round at a second, as a reader does it with the slider. */
const at = (page: Page, second: number) => page.locator("#arena-place").fill(String(second));
const last = async (page: Page) => at(page, Number(await page.locator("#arena-place").getAttribute("max")));

for (const [lang, prefix] of Object.entries(PREFIXES) as [keyof typeof PREFIXES, string][]) {
  test(`${prefix}/arena/ can be read by everybody, at every width`, async ({ page }) => {
    const problems: string[] = [];
    page.on("console", (message) => ["error", "warning"].includes(message.type()) && problems.push(message.text()));
    page.on("pageerror", (error) => problems.push(error.message));
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(`${prefix}/arena/`);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(ARENA[lang].title);
    await expect(page.locator("#arena-when")).toHaveText(ARENA[lang].trial);
    await expect(page.locator("nav a[aria-current=page]")).toHaveText(ARENA[lang].name);
    // Each state of the stage has its own colours.
    for (const [name, second] of [["lost-off", 60], ["lost-record", 200], ["off", 200], ["part-died", 200]] as const) {
      await choose(page, name);
      await (second === 200 ? last(page) : at(page, second));
      for (const scheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        const { violations } = await new AxeBuilder({ page }).analyze();
        expect(violations.map((violation) => `${name} ${scheme}: ${violation.id} ${violation.nodes.map((node) => node.html).slice(0, 2)}`)).toEqual([]);
      }
      for (const width of [320, 375, 768, 1440]) {
        await page.setViewportSize({ width, height: 800 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${name} ${width}`).toBeLessThanOrEqual(0);
      }
      if (lang === "fr") {
        const texts = await page.locator("main").evaluate((main) => {
          const found: string[] = [];
          const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
          for (let node = walker.nextNode(); node; node = walker.nextNode()) if (!node.parentElement!.closest("script, style")) found.push(node.textContent!);
          for (const element of main.querySelectorAll("[aria-label], [aria-valuetext]")) found.push(element.getAttribute("aria-label") ?? "", element.getAttribute("aria-valuetext") ?? "");
          return found;
        });
        expect(texts.filter((text) => TYPED.test(text))).toEqual([]);
      }
    }
    await isEasyToUse(page);
    expect(problems).toEqual([]);
  });
}

test("plays by itself: it falls, is healed, and the judge has the last word", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.clock.install();
  await page.goto("/arena/");
  await choose(page, "off");
  const stage = page.locator("#arena");
  await expect(page.getByRole("button", { name: EN.controls.pause })).toBeVisible();
  await expect(stage).toHaveAttribute("data-server", "takes");
  // One look every tenth of a second, as long as the round takes. What was seen is kept in its order.
  const seen: string[] = [];
  let flew = 0;
  for (let tenth = 0; tenth < 1200; tenth++) {
    await page.clock.runFor(100);
    const [server, now, flying, over] = await stage.evaluate((element) => [element.dataset["server"]!, element.querySelector("#arena-now")!.textContent!, element.querySelectorAll("#arena-air i.no").length, !element.querySelector<HTMLElement>("#arena-verdict")!.hidden] as const);
    flew += flying;
    for (const one of [server, now]) if (!seen.includes(one)) seen.push(one);
    if (over) break;
  }
  const order = ["takes", EN.attacks.off.done, "refuses", EN.healer.SwitchedOn(1), EN.healer.Answering(1), EN.results.survived];
  expect(order.map((one) => seen.indexOf(one))).toEqual(order.map((one) => seen.indexOf(one)).toSorted((a, b) => a - b));
  expect(seen).toEqual(expect.arrayContaining(order));
  expect(flew).toBeGreaterThan(0);
  const { verdict } = raw("off");
  await expect(page.locator("#arena-verdict")).toHaveText(EN.verdict(verdict, true));
  await expect(page.locator("#arena-clock")).toHaveText(EN.clock.seconds(verdict.down));
  await expect(page.locator("#arena-store")).toHaveText(EN.stored(51, 51));
  await expect(page.getByRole("button", { name: EN.controls.again })).toBeVisible();
});

test("does not move by itself for somebody who asked for less motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/arena/");
  await page.locator("#arena").scrollIntoViewIfNeeded();
  const before = await page.locator("#arena-place").inputValue();
  await page.waitForTimeout(1500);
  await expect(page.locator("#arena-place")).toHaveValue(before);
  await page.getByRole("button", { name: EN.controls.play }).click();
  await expect(page.locator("#arena-place")).not.toHaveValue(before);
  await expect(page.locator("#arena-air i")).toHaveCount(0);
});

test("says who won, also when it was the attack or nobody", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/arena/");
  for (const [name, result, why] of [["lost-off", "won", "too_late"], ["lost-record", "won", "changed"], ["crowded", "unjudged", "crowded"], ["part-died", "unjudged", "part_died"], ["forged", "survived", null]] as const) {
    await choose(page, name);
    await last(page);
    await expect(page.locator("#arena-now"), name).toHaveText(EN.results[result]);
    if (why) await expect(page.locator("#arena-verdict"), name).toContainText(EN.why[why]);
    // The round in words belongs to the round on the stage.
    await expect(page.locator("#arena-log tr"), name).not.toHaveCount(0);
  }
  await expect(page.locator("#arena-log")).toContainText(EN.events.forged(20, 0));
  // The list says why, too.
  for (const [name, why] of [["lost-off", "too_late"], ["lost-record", "changed"], ["crowded", "crowded"], ["part-died", "part_died"]] as const) await expect(line(page, name), name).toContainText(EN.why[why]);
  // Six refused seconds are written down of the round whose part died, though nobody judged it.
  await choose(page, "part-died");
  await last(page);
  await expect(page.locator("#arena-clock")).toHaveText(EN.clock.seconds(6));
  await choose(page, "lost-record");
  await last(page);
  await expect(page.locator("#arena-cells .changed")).toHaveCount(1);
});

test("keeps what it shows if another round does not come, and says so", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/arena/");
  await choose(page, "off");
  for (const answer of [{ status: 404, body: "no" }, { body: "{}" }, { body: "<p>" }, null]) {
    await page.route("**/arena/ten.json", (route) => (answer ? route.fulfill(answer) : route.abort()));
    await page.locator('#arena-choose input[value="ten"]').click();
    await expect(page.locator("#arena-when")).toHaveText(EN.controls.failed);
    await expect(page.locator("#arena-choose input:checked")).toHaveValue("off");
    await expect(page.locator("#arena-file")).toHaveAttribute("href", "/arena/off.json");
    await page.unroute("**/arena/ten.json");
    await choose(page, "record");
    await choose(page, "off");
  }
  expect(problems).toEqual([]);
});

test("plays from the very start, also if the first picture carries an earlier time", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await page.addInitScript(() => {
    const ask = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (then) => ask((time) => then(time - 30));
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/arena/");
  await at(page, 0);
  await page.getByRole("button", { name: EN.controls.play }).click();
  await expect(page.locator("#arena-place")).not.toHaveValue("0");
  expect(problems).toEqual([]);
});

test("can be used with the keyboard alone", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/arena/");
  const place = page.getByRole("slider", { name: EN.controls.place });
  const before = Number(await place.inputValue());
  await place.press("ArrowRight");
  await expect(place).toHaveValue(String(before + 1));
  await expect(place).toHaveAttribute("aria-valuetext", new RegExp(`^${EN.controls.second(before + 1)}: `));
  await page.getByRole("button", { name: EN.controls.play }).press("Enter");
  await expect(page.getByRole("button", { name: EN.controls.pause })).toBeFocused();
});

test("tells the whole round without scripts", async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto("http://localhost:4331/arena/");
  await expect(page.locator("#arena-verdict")).toBeVisible();
  await expect(page.locator("#arena-controls")).toBeHidden();
  await expect(page.locator("#arena-choose")).toBeHidden();
  await expect(page.locator("#arena-attack")).toHaveAttribute("d", /^M20 0V/);
  await expect(page.locator("#arena-log tr").first()).toContainText(EN.events.begin);
  await expect(page.locator("noscript p")).toHaveText(EN.noScript);
  await context.close();
});

test("serves each round as it was written", async ({ request }) => {
  for (const name of ["off", "part-died"]) expect(await (await request.get(`/arena/${name}.json`)).json()).toEqual(raw(name));
});

const REAL = readdirSync(new URL("../evidence/arena/", import.meta.url)).filter((name) => name.endsWith(".json")).toSorted().reverse()
  .map((name) => ({ name, file: JSON.parse(readFileSync(new URL(`../evidence/arena/${name}`, import.meta.url), "utf8")) }));
const began = (file: { steps: { kind: string }[] }) => file.steps.some(({ kind }) => kind !== "unready");
/** Whether there is anything to play: of a round that only wrote down its beginning, the stage shows the end at once. */
const playable = (file: { steps: { kind: string }[] }) => file.steps.some(({ kind }) => kind !== "unready" && kind !== "begin");
/** The one that the stage offers: a round that never began cannot be played. */
const newestOf = (attack: string) => REAL.find(({ file }) => file.verdict.attack === attack && began(file))!;
/** Whether any second of it was written down: without one nothing was measured. */
const looked = (file: { steps: { kind: string }[] }) => file.steps.some(({ kind }) => kind === "second");
/** Whether "no second refused" was measured: a judged round, or one of which every look is in its place. */
const measuredZero = ({ verdict: { result, why }, steps }: { verdict: { result: string; why: string[] }; steps: { kind: string; second?: number }[] }) => {
  const seconds = steps.filter(({ kind }) => kind === "second").map(({ second }) => second!);
  // The judge takes looks up to six seconds apart, from the first second of the round to its last but six (arena/parts/judge.py).
  const whole = seconds[0] === 0 && seconds.at(-1)! >= 104 && seconds.every((second, i) => i === 0 || second - seconds[i - 1]! <= 6);
  return result !== "unjudged" || why.every((one) => one === "attack_failed" || one === "healer_died" || (one === "too_slow" && whole));
};
/** The line of one round in the list of all of them. */
const line = (page: Page, name: string) => page.locator("#arena-each li").filter({ has: page.locator(`a[href="/arena/${name}.json"]`) });

test("is part of the site that is published only with real rounds, and counts all of them", async ({ page, request }) => {
  const answer = await page.goto("http://localhost:4330/arena/");
  expect(answer!.status()).toBe(REAL.length > 0 ? 200 : 404);
  if (REAL.length === 0) return;
  await expect(page.locator("#arena-when")).not.toHaveText(EN.trial);
  const shown = ATTACKS.filter(newestOf);
  // The newest of each attack, in the order of the attacks, and no word of how it ended.
  expect(await page.locator("#arena-choose input").evaluateAll((all) => all.map((one) => (one as HTMLInputElement).value + ".json"))).toEqual(shown.length > 1 ? shown.map((attack) => newestOf(attack).name) : []);
  expect(await page.locator("#arena-choose label").allTextContents()).toEqual(shown.length > 1 ? shown.map((attack) => EN.attacks[attack].name) : []);
  await expect(page.locator("#arena-file")).toHaveAttribute("href", `/arena/${newestOf(shown[0]!).name}`);
  // The headline of the table, in words of its own.
  const ended = (result: string) => REAL.filter(({ file }) => file.verdict.result === result).length;
  await expect(page.locator("main")).toContainText(`${REAL.length} rounds up to `);
  await expect(page.locator("main")).toContainText(new RegExp(`The platform survived ${ended("survived")} times?\\. The attack won ${ended("won")} times?\\. Could not be judged: ${ended("unjudged")}\\.`));
  // The table and the list hold every round, also one that the attack won.
  const count = (attack: string, result?: string) => REAL.filter(({ file }) => file.verdict.attack === attack && (!result || file.verdict.result === result));
  const cells = await page.locator("#arena-tally tbody tr").evaluateAll((rows) => rows.map((row) => [...row.children].map((cell) => cell.textContent!)));
  const played = ATTACKS.filter((attack) => count(attack).length > 0);
  expect(cells.map((row) => row.slice(0, 2))).toEqual(played.map((attack) => [EN.attacks[attack].name, EN.tally.of(count(attack, "survived").length, count(attack).length)]));
  for (const [i, attack] of played.entries()) {
    // Where the judge counted every round, the cell is the most that the judge says. Where not, it is no less, or says that nothing was measured.
    const judged = count(attack).filter(({ file }) => file.verdict.sent > 0 && looked(file));
    const most = Math.max(0, ...judged.map(({ file }) => file.verdict.down));
    const known = judged.filter(({ file }) => file.verdict.down > 0 || measuredZero(file)).length;
    const note = known < judged.length ? ` (${EN.group.unmeasured(judged.length - known)})` : "";
    if (judged.length === count(attack).length) expect(cells[i]![2]).toBe(known === 0 ? EN.tally.unmeasured : `${EN.clock.seconds(most)}${note}`);
    else if (cells[i]![2] !== EN.tally.unmeasured) expect(parseInt(cells[i]![2]!, 10)).toBeGreaterThanOrEqual(most);
  }
  for (const { name, file } of REAL.filter(({ file }) => file.verdict.result !== "survived")) {
    for (const why of file.verdict.why) await expect(line(page, name.replace(".json", ""))).toContainText(why === "part_died" && !began(file) ? EN.diedEarly : EN.why[why as "lost"]);
  }
  // One group for each attack that was played, in the order of the attacks, the newest first within it, and none left out.
  expect(await page.locator("#arena-each details").evaluateAll((all) => all.map((one) => [...one.querySelectorAll('a[href$=".json"]')].map((link) => link.getAttribute("href"))))).toEqual(played.map((attack) => count(attack).map(({ name }) => `/arena/${name}`)));
  for (const [i, attack] of played.entries()) {
    const summary = page.locator("#arena-each summary").nth(i);
    await expect(summary).toContainText(EN.attacks[attack].name);
    await expect(summary).toContainText(EN.group.counts(count(attack).length, count(attack, "survived").length, count(attack, "won").length, count(attack, "unjudged").length));
  }
  for (const { name, file } of [REAL[0]!, REAL.at(-1)!]) expect(await (await request.get(`http://localhost:4330/arena/${name}`)).json()).toEqual(file);
});

test("plays each real attack to its end, as the judge counted it", async ({ page }) => {
  test.skip(REAL.length === 0);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("http://localhost:4330/arena/");
  for (const attack of ATTACKS.filter(newestOf)) {
    const { name, file } = newestOf(attack);
    await choose(page, name.replace(".json", ""));
    // Until it has been played, the stage does not tell how it ends.
    if (playable(file)) await expect(page.locator("#arena-verdict"), attack).toBeHidden();
    await last(page);
    await expect(page.locator("#arena-now"), attack).toHaveText(EN.results[file.verdict.result as "survived"]);
    if (!looked(file) || (file.verdict.sent > 0 && file.verdict.down === 0 && !measuredZero(file))) {
      await expect(page.locator("#arena-clock"), attack).toHaveText(EN.tally.unmeasured);
      continue;
    }
    // A round whose part died was never counted, and its zeros are not shown.
    if (file.verdict.sent === 0) continue;
    await expect(page.locator("#arena-clock"), attack).toHaveText(EN.clock.seconds(file.verdict.down));
    await expect(page.locator("#arena-store"), attack).toHaveText(EN.stored(file.verdict.stored, file.verdict.sent));
  }
});

test("shows the stage when an attack is chosen on a phone, and nobody has to wait for the judge", async ({ page }) => {
  // The real page: the trial offers nine rounds, and their names alone fill a phone.
  const broken = newestOf("broken");
  test.skip(!broken || !playable(broken.file));
  await page.setViewportSize({ width: 375, height: 800 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("http://localhost:4330/arena/");
  await expect(page.locator("#arena-server")).not.toBeInViewport();
  await choose(page, broken.name.replace(".json", ""));
  await expect(page.locator("#arena-server")).toBeInViewport();
  await expect(page.locator('#arena-choose input:checked')).toBeInViewport();
  await expect(page.locator("#arena-verdict")).toBeHidden();
  const skip = page.getByRole("button", { name: EN.controls.skip });
  await skip.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#arena-now")).toHaveText(EN.results[broken.file.verdict.result as "survived"]);
  await expect(skip).toBeDisabled();
  await expect(page.getByRole("button", { name: EN.controls.again })).toBeFocused();
});

for (const script of [true, false]) {
  test(`keeps the rounds closed in one group for each attack, which the keyboard opens${script ? "" : " also without scripts"}`, async ({ browser }) => {
    const context = await browser.newContext({ javaScriptEnabled: script, reducedMotion: "reduce", viewport: { width: 375, height: 812 } });
    const page = await context.newPage();
    await page.goto("http://localhost:4331/arena/");
    await expect(line(page, "off")).toBeHidden();
    const crowded = page.locator("#arena-each details", { has: page.locator('a[href="/arena/crowded.json"]') });
    const summary = crowded.locator("summary");
    // Closed, it already says how many nobody judged, and counts none of them as survived.
    const files = readdirSync(new URL("../pages/fixtures/arena/", import.meta.url)).filter((name) => !name.startsWith("door-")).map((name) => raw(name.replace(".json", "")));
    const rounds = files.filter((file) => file.attack === raw("crowded").attack).map((file) => file.verdict);
    const count = (result: string) => rounds.filter((verdict) => verdict.result === result).length;
    expect(count("unjudged")).toBeGreaterThan(0);
    await expect(summary).toContainText(EN.group.counts(rounds.length, count("survived"), count("won"), count("unjudged")));
    await summary.focus();
    await page.keyboard.press("Enter");
    await expect(line(page, "crowded")).toBeVisible();
    await expect(line(page, "crowded").getByRole("link")).toHaveAttribute("href", "/arena/crowded.json");
    // All of them open, at the narrowest phones.
    for (const other of await page.locator("#arena-each details").all()) if ((await other.getAttribute("open")) === null) await other.locator("summary").press("Enter");
    await expect(page.locator("#arena-each details:not([open])")).toHaveCount(0);
    for (const width of [320, 375]) {
      await page.setViewportSize({ width, height: 812 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), String(width)).toBeLessThanOrEqual(0);
    }
    if (script) expect((await new AxeBuilder({ page }).include("#rounds, #arena-each").analyze()).violations).toEqual([]);
    await context.close();
  });
}
