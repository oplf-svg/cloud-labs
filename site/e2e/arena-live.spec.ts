import { readFileSync, readdirSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Request } from "@playwright/test";
import DOMAIN from "../packages/core/data/domain.json" with { type: "json" };
import PLACES from "../packages/core/data/places.json" with { type: "json" };
import { ARENA } from "../pages/src/text/arena.ts";
import { isEasyToUse } from "../scripts/ease.ts";

// A live round, a shared address and ?show, in the trial build. The pages are asked for under the names of the real copies, and
// every request is answered here: the site from this computer, the arena's two addresses (start.invalid, read.invalid) by the test. Nothing reaches the internet.
const EN = ARENA.en;
const LIVE = EN.live;
const AWS = `https://${DOMAIN.copies.aws}.${DOMAIN.domain}`;
const json = (path: string) => JSON.parse(readFileSync(new URL(`../pages/fixtures/${path}.json`, import.meta.url), "utf8"));

type Reply = { status?: number; body?: unknown } | "gone";
type Door = (path: string, request: Request) => Reply;
/** An address that the page is built without, as if arena.json had none. */
type Without = "start" | "read" | null;

/** Gives back the door's calls, in their order. */
async function serve(page: Page, door: Door, copy = "aws", from = 4331, without: Without = null): Promise<Request[]> {
  const calls: Request[] = [];
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.hostname === "start.invalid" || url.hostname === "read.invalid") {
      // Each address answers only its own paths.
      expect(url.hostname === "start.invalid").toBe(url.pathname === "/start");
      calls.push(request);
      const reply = door(url.pathname, request);
      if (reply === "gone") return route.abort();
      return route.fulfill({ status: reply.status ?? 200, contentType: "application/json", headers: { "access-control-allow-origin": request.headers()["origin"] ?? "*" }, body: JSON.stringify(reply.body ?? {}) });
    }
    if (url.hostname === "localhost") return route.continue();
    const own: string[] = [PLACES.aws, PLACES.azure, PLACES.gcp, DOMAIN.domain, `${DOMAIN.copies.aws}.${DOMAIN.domain}`];
    if (!own.includes(url.hostname)) return route.abort();
    const answer = await route.fetch({ url: `http://localhost:${from}${url.pathname}${url.search}` });
    const headers = { ...answer.headers(), "x-copy": copy };
    if (!without || !answer.headers()["content-type"]?.includes("html")) return route.fulfill({ response: answer, headers });
    return route.fulfill({ response: answer, headers, body: (await answer.text()).replace(`data-${without}="https://${without}.invalid"`, `data-${without}=""`) });
  });
  return calls;
}
const state = (name: string, over: object = {}) => ({ ...json(`door/${name}`), ...over });
const closedDoor: Door = () => ({ body: state("closed") });
const startButtons = (page: Page) => page.locator("#arena-start button");
const OFF = json("arena/off");
const NAME = "20261228-120004-e41jrq";

/** A round that runs: the door's answer to /state, and then what it says next. */
const running = (over: object = {}) => ({ ...json("arena/door-running"), ...over });

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

const ON_FILE = JSON.parse(readFileSync(new URL("../packages/core/data/arena.json", import.meta.url), "utf8")) as { start: string | null; read: string | null };
test("is closed on the published site: with no address on file it asks nobody", async ({ page }) => {
  const outside: string[] = [];
  page.on("request", (request) => !["localhost", `${DOMAIN.copies.aws}.${DOMAIN.domain}`].includes(new URL(request.url()).hostname) && outside.push(request.url()));
  await serve(page, closedDoor, "aws", 4330);
  // An address that is on file is answered here too, as closed.
  if (ON_FILE.read) await page.route(`${ON_FILE.read}/**`, (route) => route.fulfill({ headers: { "access-control-allow-origin": AWS }, json: state("closed") }));
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-door")).toHaveText(LIVE.closed);
  await expect(page.locator("#arena-start")).toBeHidden();
  expect(await page.content()).not.toContain(".invalid");
  expect(outside.filter((url) => url !== `${ON_FILE.read}/state`)).toEqual([]);
});

test("is closed while the door says so: no button, a recording on the stage, and one question", async ({ page }) => {
  const calls = await serve(page, closedDoor);
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-door")).toHaveText(LIVE.closed);
  await page.waitForTimeout(2500);
  await expect(page.locator("#arena-start")).toBeHidden();
  await expect(page.locator("#arena-when")).toHaveText(EN.trial);
  await expect(page.locator("#arena-elsewhere")).toBeHidden();
  expect(calls.map((call) => new URL(call.url()).pathname)).toEqual(["/state"]);
});

test("is closed while the door cannot be reached or read", async ({ page }) => {
  for (const reply of ["gone", { status: 503, body: { error: "trouble" } }, { body: { on: true } }, { status: 429, body: "Rate Exceeded" }] as Reply[]) {
    await page.unrouteAll({ behavior: "wait" });
    await serve(page, () => reply);
    await page.goto(`${AWS}/arena/`);
    await expect(page.locator("#arena-door"), JSON.stringify(reply)).toHaveText(LIVE.unreachable);
    await expect(page.locator("#arena-start")).toBeHidden();
  }
});

test("reads without a way to start: it watches the round that runs and offers none", async ({ page }) => {
  const calls = await serve(page, () => ({ body: running() }), "aws", 4331, "start");
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
  await expect(page.locator("#arena-server")).toHaveText(EN.server.refuses);
  // What is on the stage runs now, so nothing calls it a recording.
  await expect(page.locator("#arena-door")).toHaveText(LIVE.shut);
  await expect(page.locator("#arena-start")).toHaveCount(0);
  expect(calls.every((call) => call.method() === "GET")).toBe(true);
});

test("has a way to start but none to read: closed, and it asks nobody", async ({ page }) => {
  const calls = await serve(page, () => ({ body: state("open") }), "aws", 4331, "read");
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-door")).toHaveText(LIVE.closed);
  await page.waitForTimeout(1500);
  await expect(page.locator("#arena-start")).toHaveCount(0);
  expect(calls).toEqual([]);
});

test("offers no start while reading does not work, though starting would", async ({ page }) => {
  const calls = await serve(page, (path) => (path === "/start" ? { status: 202, body: { round: NAME } } : "gone"));
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-door")).toHaveText(LIVE.unreachable);
  await expect(page.locator("#arena-start")).toHaveCount(0);
  expect(calls.filter((call) => call.method() === "POST")).toEqual([]);
});

test("starts a round with the keyboard, shows only what is written down, and ends with the judge", async ({ page }) => {
  let looks = 0;
  let started = false;
  const calls = await serve(page, (path) => {
    if (path === "/start") {
      started = true;
      return { status: 202, body: { round: NAME } };
    }
    if (!started) return { body: state("open") };
    looks++;
    // First nothing is written, then the round as it was at second 27, then its verdict.
    if (looks === 1) return { body: state("open", { state: "starting", round: NAME, attack: "off", time: 1798459205, started: 1798459204, next: 1798459504, steps: [], healer: [], verdict: null }) };
    if (looks === 2) return { body: running() };
    return { body: running({ ...OFF, round: NAME, state: "resetting" }) };
  });
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-door")).toHaveText(LIVE.open(19));
  await expect(startButtons(page)).toHaveCount(5);
  await startButtons(page).first().press("Enter");
  await expect(page.locator("#arena-note")).toHaveText(LIVE.starting);
  await expect(page.locator("#arena")).toBeHidden();
  await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
  await expect(page).toHaveURL(`${AWS}/arena/?round=${NAME}`);
  await expect(page.locator("#arena")).toBeVisible();
  await expect(page.locator("#arena-server")).toHaveText(EN.server.refuses);
  await expect(page.locator("#arena-controls")).toBeHidden();
  await expect(page.locator("#arena-verdict")).toBeHidden();
  await expect(startButtons(page).first()).toBeDisabled();
  await expect(page.locator("#arena-door")).toHaveText(LIVE.running);
  await expect(page.locator("#arena-now")).toHaveText(EN.results.survived);
  await expect(page.locator("#arena-when")).toHaveText(LIVE.over);
  await expect(page.locator("#arena-controls")).toBeVisible();
  await expect(page.locator("#arena-address")).toHaveAttribute("href", `/arena/?round=${NAME}`);
  // The round is over, though the arena still puts things back: the page says when the next can be started.
  await expect(page.locator("#arena-door")).toHaveText(LIVE.soon(1798459504 - 1798459231));
  const post = calls.filter((call) => call.method() === "POST");
  expect(post).toHaveLength(1);
  // A plain string: with a header of its own the browser would ask first, and the door answers no such question.
  expect(post[0]!.postData()).toBe('{"attack":"off"}');
  expect(post[0]!.headers()["content-type"]).toBe("text/plain;charset=UTF-8");
  const after = calls.length;
  await page.waitForTimeout(2500);
  expect(calls.length).toBe(after);
});

test("does not take a round for over because the reader has not heard of it yet", async ({ page }) => {
  let looks = 0;
  let started = false;
  await serve(page, (path) => {
    if (path === "/start") {
      started = true;
      return { status: 202, body: { round: NAME } };
    }
    if (path !== "/state") return json("door/unknown");
    // Another copy of the reader still answers what it read a moment ago.
    return { body: !started || ++looks < 3 ? state("open") : running() };
  });
  await page.goto(`${AWS}/arena/`);
  await startButtons(page).first().click();
  await expect(page.locator("#arena-note")).toHaveText(LIVE.starting);
  await expect(page.locator("#arena-server")).toHaveText(EN.server.refuses);
  await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
});

for (const [reply, says] of [[{ status: 409, body: { error: "busy" } }, LIVE.busy], ["gone", LIVE.noAnswer]] as [Reply, string][]) {
  test(`goes on saying "${says}" while it shows the round that runs`, async ({ page }) => {
    let pressed = false;
    await serve(page, (path) => {
      if (path !== "/start") return { body: pressed ? running() : state("open") };
      pressed = true;
      return reply;
    });
    await page.goto(`${AWS}/arena/`);
    await startButtons(page).first().click();
    await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
    await page.waitForTimeout(2500);
    await expect(page.locator("#arena-note")).toHaveText(says);
  });
}

test("does not take another's round for over because one copy of the reader is behind", async ({ page }) => {
  let pressed = false;
  let looks = 0;
  await serve(page, (path) => {
    if (path === "/start") {
      pressed = true;
      return { status: 409, body: { error: "busy" } };
    }
    if (path !== "/state") return json("door/unknown");
    if (!pressed) return { body: state("open") };
    return { body: ++looks === 2 ? state("open") : running() };
  });
  await page.goto(`${AWS}/arena/`);
  await startButtons(page).first().click();
  await expect.poll(() => looks, { timeout: 10_000 }).toBeGreaterThan(3);
  await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
});

// 2
for (const [name, reply, says] of [["yours", json("door/limit"), LIVE.yours], ["day", { status: 409, body: { error: "day" } }, LIVE.used]] as [string, Reply, string][]) {
  test(`takes a reader on a phone to why, after "${name}"`, async ({ page }) => {
    let pressed = false;
    await page.setViewportSize({ width: 375, height: 700 });
    await serve(page, (path) => {
      if (path !== "/start") return { body: state("open", { left: pressed && name === "day" ? 0 : 5 }) };
      pressed = true;
      return reply;
    });
    await page.goto(`${AWS}/arena/`);
    await startButtons(page).last().press("Enter");
    await expect(page.locator("#arena-door")).toHaveText(says);
    await expect(page.locator("#arena-door")).toBeFocused();
    await expect(page.locator("#arena-door")).toBeInViewport();
  });
}

// 4
test("gives the recording that it puts back its own address", async ({ page }) => {
  const verdict = { ...OFF.verdict, result: "unjudged", why: ["not_ready"] };
  await serve(page, () => ({ body: state("open", { state: "resetting", round: NAME, attack: "off", steps: [{ kind: "unready", at: 1798459204000 }], healer: [], verdict }) }), "aws", 4330);
  await page.route(`${ON_FILE.read ?? "https://none.invalid"}/**`, (route) => route.abort());
  await page.goto(`${AWS}/arena/?show`);
  const own = await page.locator("#arena-address").getAttribute("href");
  expect(own).not.toContain(NAME);
});

test("says so when somebody else has used up the day just now", async ({ page }) => {
  let pressed = false;
  await serve(page, (path) => {
    if (path !== "/start") return { body: state("open", { left: pressed ? 0 : 1 }) };
    pressed = true;
    return { status: 409, body: { error: "day" } };
  });
  await page.goto(`${AWS}/arena/`);
  await startButtons(page).first().click();
  await expect(page.locator("#arena-door")).toHaveText(LIVE.used);
});

test("keeps the reader's choice while a round runs, however slowly it comes", async ({ page }) => {
  await serve(page, () => ({ body: running() }));
  await page.route("**/arena/record.json", async (route) => {
    await new Promise((done) => setTimeout(done, 3000));
    return route.fulfill({ json: json("arena/record") });
  });
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-server")).toHaveText(EN.server.refuses);
  await page.locator('#arena-choose input[value="record"]').check();
  await expect(page.locator("#arena-when")).toHaveText(EN.trial, { timeout: 10_000 });
  await expect(page.locator('#arena-choose input[value="record"]')).toBeChecked();
  await expect(page.locator("#arena-controls")).toBeVisible();
  await page.waitForTimeout(2500);
  await expect(page.locator("#arena-when")).toHaveText(EN.trial);
});

test("does not say a word twice to a screen reader while a round runs", async ({ page }) => {
  await serve(page, () => ({ body: running() }));
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-server")).toHaveText(EN.server.refuses);
  await page.evaluate(() => {
    const changes: string[] = [];
    (window as unknown as { changes: string[] }).changes = changes;
    for (const one of document.querySelectorAll('[role="status"]')) new MutationObserver(() => changes.push(one.textContent!)).observe(one, { childList: true, subtree: true, characterData: true });
  });
  await page.waitForTimeout(4500);
  expect(await page.evaluate(() => (window as unknown as { changes: string[] }).changes)).toEqual([]);
});

test("starts the show again on a reload", async ({ page }) => {
  await serve(page, closedDoor, "aws", 4330);
  await page.goto(`${AWS}/arena/?show`);
  await page.getByRole("button", { name: LIVE.next }).press("Enter");
  await expect(page.locator("input[name=arena-round]:checked")).toHaveAttribute("data-attack", "broken");
  await expect(page).toHaveURL(`${AWS}/arena/?show`);
  await page.reload();
  await expect(page.locator("#arena-showing")).toBeVisible();
});

test("says why a start was refused, and never sends it again", async ({ page }) => {
  for (const [reply, says] of [[json("door/limit"), LIVE.yours], [{ status: 503, body: { error: "off" } }, LIVE.off], [{ status: 503, body: { error: "trouble" } }, LIVE.trouble], ["gone", LIVE.noAnswer]] as [Reply, string][]) {
    await page.unrouteAll({ behavior: "wait" });
    const calls = await serve(page, (path) => (path === "/start" ? reply : { body: state("open") }));
    await page.goto(`${AWS}/arena/`);
    await startButtons(page).first().click();
    await expect(page.locator(says === LIVE.yours ? "#arena-door" : "#arena-note"), says).toHaveText(says);
    expect(calls.filter((call) => call.method() === "POST")).toHaveLength(1);
    if (says === LIVE.yours) for (const button of await startButtons(page).all()) await expect(button).toBeDisabled();
    await expect(page.locator("#arena")).toBeVisible();
  }
});

test("says when the day is used up, the arena is stuck, or a pause is on", async ({ page }) => {
  for (const [over, says] of [[{ left: 0 }, LIVE.used], [{ state: "stuck" }, LIVE.stuck], [{ next: 1798459100 }, LIVE.soon(100)]] as const) {
    await page.unrouteAll({ behavior: "wait" });
    await serve(page, () => ({ body: state("open", over) }));
    await page.goto(`${AWS}/arena/`);
    await expect(page.locator("#arena-door")).toHaveText(says);
    await expect(startButtons(page).first()).toBeDisabled();
  }
});

test("says that a round was lost, and draws no end for it", async ({ page }) => {
  const lost = json("door/lost");
  let looks = 0;
  await serve(page, (path) => {
    if (path !== "/state") return { body: lost };
    return { body: ++looks < 3 ? state("open", { ...lost, state: "running", round: NAME, attack: "off", started: 1798459204, time: 1798459235 }) : state("open", { time: 1798459500 }) };
  });
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
  await expect(page.locator("#arena-note")).toHaveText(LIVE.lost);
  await expect(page.locator("#arena-verdict")).toBeHidden();
  await expect(page.locator("#arena-log")).not.toContainText(EN.events.end);
  await expect(page.locator("#arena-server")).toHaveText(EN.server.missing);
});

for (const [name, why] of [["part-died", "part_died"], ["crowded", "crowded"]] as const) {
  test(`tells of a live round that ends as ${name} what the judge says`, async ({ page }) => {
    const file = json(`arena/${name}`);
    let looks = 0;
    await serve(page, () => {
      const current = ++looks < 2;
      return { body: state("open", { ...file, state: current ? "running" : "resetting", verdict: current ? null : file.verdict, round: file.round, started: 1798459204, time: 1798459240 }) };
    });
    await page.goto(`${AWS}/arena/`);
    await expect(page.locator("#arena-now")).toHaveText(EN.results.unjudged);
    await expect(page.locator("#arena-verdict")).toContainText(EN.why[why]);
  });
}

test("says that a round never began if the arena was not ready", async ({ page }) => {
  const verdict = { ...OFF.verdict, result: "unjudged", why: ["not_ready"] };
  await serve(page, () => ({ body: state("open", { state: "resetting", round: NAME, attack: "off", steps: [{ kind: "unready", at: 1798459204000 }], healer: [], verdict }) }));
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-note")).toHaveText(LIVE.unready);
  // The stage is not left empty: the recording is back, as what it is.
  await expect(page.locator("#arena")).toBeVisible();
  await expect(page.locator("#arena-when")).toHaveText(EN.trial);
});

test("keeps the last picture when the news stops, says so, and in the end stops asking", async ({ page }) => {
  let looks = 0;
  const calls = await serve(page, () => (++looks < 3 ? { body: running({ on: looks === 1, started: 1798459204 }) } : "gone"));
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-note")).toHaveText(LIVE.news);
  const picture = await page.locator(".floor").innerText();
  await expect(page.locator("#arena-note")).toHaveText(LIVE.gaveUp, { timeout: 20_000 });
  expect(await page.locator(".floor").innerText()).toBe(picture);
  await expect(page.locator("#arena-start")).toBeHidden();
  // Nothing says any more that the round runs, or that this is a recording.
  await expect(page.locator("#arena-when")).toHaveText("");
  await expect(page.locator("#arena-door")).toHaveText("");
  const after = calls.length;
  await page.waitForTimeout(2500);
  expect(calls.length).toBe(after);
});

test("watches on when the arena closes in the middle of a round, and takes the buttons away", async ({ page }) => {
  let looks = 0;
  await serve(page, () => ({ body: running({ on: ++looks < 3 }) }));
  await page.goto(`${AWS}/arena/`);
  await expect(page.locator("#arena-start")).toBeVisible();
  await expect(page.locator("#arena-door")).toHaveText(LIVE.shut);
  await expect(page.locator("#arena-start")).toBeHidden();
  await expect(page.locator("#arena-when")).toHaveText(LIVE.now);
});

test("says that it knows no round of a name, and labels the one it shows as what it is", async ({ page }) => {
  const calls = await serve(page, (path) => (path === "/state" ? { body: state("closed") } : json("door/unknown")));
  for (const name of ["20990101-000000-abcdef", "..%2Fsecret", "off"]) {
    await page.goto(`${AWS}/arena/?round=${name}`);
    await expect(page.locator("#arena-note"), name).toHaveText(LIVE.unknown);
    await expect(page.locator("#arena-when")).toHaveText(EN.trial);
  }
  // Only a name in its form goes to the door.
  expect(calls.map((call) => new URL(call.url()).pathname).filter((path) => path !== "/state")).toEqual(["/rounds/20990101-000000-abcdef"]);
});

test("shows a round of the door by its address, also while the arena is closed", async ({ page }) => {
  await serve(page, (path) => (path === "/state" ? { body: state("closed") } : { body: { ...OFF, round: NAME } }));
  await page.goto(`${AWS}/arena/?round=${NAME}`);
  await expect(page.locator("#arena-when")).toHaveText(EN.recording("December 28, 2026"));
  await expect(page.locator("#arena-file")).toHaveAttribute("href", `https://read.invalid/rounds/${NAME}`);
  await expect(page.locator("#arena-start")).toBeHidden();
});

const REAL = readdirSync(new URL("../evidence/arena/", import.meta.url)).filter((name) => name.endsWith(".json")).toSorted()[0]!.replace(".json", "");
test("shows a recorded round by its address on every copy, without asking the door", async ({ page }) => {
  for (const host of [PLACES.azure, PLACES.gcp]) {
    await page.unrouteAll({ behavior: "wait" });
    const calls = await serve(page, closedDoor, "azure", 4330);
    await page.goto(`https://${host}/arena/?round=${REAL}`);
    await expect(page.locator("#arena-address")).toHaveAttribute("href", `/arena/?round=${REAL}`);
    await expect(page.locator("#arena-file")).toHaveAttribute("href", `/arena/${REAL}.json`);
    await expect(page.locator("#arena-when")).not.toHaveText(EN.trial);
    await expect(page.locator("#arena-door")).toHaveCount(0);
    await expect(page.locator("#arena-elsewhere a")).toHaveAttribute("href", `https://${PLACES.aws}/arena/?round=${REAL}`);
    expect(calls).toEqual([]);
  }
});

test("asks the door from the domain only when the copy on AWS has answered", async ({ page }) => {
  for (const [copy, asked] of [["azure", 0], ["gcp", 0], ["aws", 1]] as const) {
    await page.unrouteAll({ behavior: "wait" });
    const calls = await serve(page, closedDoor, copy);
    await page.goto(`https://${DOMAIN.domain}/arena/`);
    await expect.poll(() => calls.length, copy).toBe(asked);
    await expect(page.locator("#arena-elsewhere")).toBeVisible({ visible: copy !== "aws" });
  }
});

test("presents the three attacks that do damage from recordings, and starts nothing by itself", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.clock.install();
  const calls = await serve(page, () => ({ body: state("open") }));
  await page.goto(`${AWS}/arena/?show`);
  await expect(page.locator("#arena-showing p")).toHaveText(LIVE.show);
  await expect(page.locator("header")).toBeHidden();
  await expect(page.locator('input[name=arena-speed][value="4"]')).toBeChecked();
  const seen: string[] = [];
  for (let second = 0; second < 130 && seen.length < 3; second++) {
    await page.clock.runFor(1000);
    const attack = await page.locator("input[name=arena-round]:checked").getAttribute("data-attack");
    if (attack && !seen.includes(attack)) seen.push(attack);
  }
  expect(seen).toEqual(["off", "broken", "record"]);
  await expect(startButtons(page)).toHaveCount(5);
  expect(calls.filter((call) => call.method() === "POST")).toEqual([]);
});

test("waits for a press in a presentation for somebody who asked for less motion", async ({ page }) => {
  await serve(page, closedDoor);
  await page.goto(`${AWS}/arena/?show`);
  const on = page.locator("input[name=arena-round]:checked");
  await expect(on).toHaveAttribute("data-attack", "off");
  const place = await page.locator("#arena-place").inputValue();
  await page.waitForTimeout(1500);
  await expect(page.locator("#arena-place")).toHaveValue(place);
  await page.getByRole("button", { name: LIVE.next }).press("Enter");
  await expect(on).toHaveAttribute("data-attack", "broken");
});

for (const [lang, prefix] of [["en", ""], ["es", "/es"], ["fr", "/fr"]] as const) {
  test(`${prefix}/arena/ with its buttons can be used at 375 and at 1280`, async ({ page }) => {
    const problems: string[] = [];
    page.on("console", (message) => ["error", "warning"].includes(message.type()) && problems.push(message.text()));
    await serve(page, () => ({ body: state("open") }));
    await page.goto(`${AWS}${prefix}/arena/`);
    await expect(startButtons(page).first()).toHaveText(ARENA[lang].live.start(ARENA[lang].attacks.off.name));
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      expect((await new AxeBuilder({ page }).analyze()).violations.map((one) => one.id)).toEqual([]);
    }
    await isEasyToUse(page);
    for (const width of [320, 375]) {
      await page.setViewportSize({ width, height: 800 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), String(width)).toBeLessThanOrEqual(0);
    }
    expect(problems).toEqual([]);
  });
}
