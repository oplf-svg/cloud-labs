// A round that runs now, a round with an address of its own, and the presentation (?show). Everything that is drawn comes from a
// round's record (record.ts); where there is none, or no news, the page says that and draws nothing in its place.
import { ARENA } from "../text/arena.ts";
import { day } from "../text/paths.ts";
import type { Lang } from "../text/types.ts";
import { NAME, readState, startAnswer, whereAt, type State } from "./door.ts";
import { lengthOf } from "./frame.ts";
import { atEnd, follow as draw, go, heard, pick, put, still } from "./player.ts";
import { ATTACKS, roundOf, unplayed, type Round } from "./record.ts";

const lang = (document.documentElement.lang in ARENA ? document.documentElement.lang : "en") as Lang;
const words = ARENA[lang];
const live = words.live;
const $ = <T extends HTMLElement>(id: string) => document.querySelector<T>(`#arena-${id}`)!;
const stage = document.querySelector<HTMLElement>("#arena")!;
const log = document.querySelector<HTMLElement>("#arena-log")!.closest<HTMLElement>(".part")!;
const address = new URLSearchParams(location.search);
const showing = address.has("show");
const { door, aws } = $("live").dataset;

function make<K extends keyof HTMLElementTagNameMap>(tag: K, fields: Partial<HTMLElementTagNameMap[K]>, ...inside: (Node | string)[]): HTMLElementTagNameMap[K] {
  const element = Object.assign(document.createElement(tag), fields);
  element.append(...inside);
  return element;
}
const buttons = ATTACKS.map((attack) => make("button", { type: "button", className: "press", onclick: () => void press(attack) }, live.start(words.attacks[attack].name)));
/** Stands in the page only while the door says that it is open. */
const start = make("fieldset", { id: "arena-start" }, make("legend", {}, live.legend), ...buttons);
/** The address of the round on the stage. */
const link = make("a", { id: "arena-address" }, live.address);
const linked = make("p", { className: "shared" }, link);

/** While a round runs, the door is asked this often, and only while the tab is seen: calls of the door switch the arena off if they are too many. */
const EVERY = 2000;
/** So many answers that do not come, and the page stops asking. */
const PATIENCE = 5;
/** A round's parts have their leases for less than this (arena/parts/common.py). So after it, no verdict will come. Seconds. */
const LONGEST = 600;

/** Whether this page may ask the door at all: it has an address, and is the copy on AWS. */
let asks = false;
/** This visitor has had their share of the day. */
let spent = false;
let following = 0;
let again: ReturnType<typeof setTimeout> | undefined;

const set = (id: string, text: string) => {
  if ($(id).textContent !== text) $(id).textContent = text;
};
const note = (text: string) => set("note", text);

interface Answer { status: number; body: unknown }
/** One call of the door, or null if nothing came that a browser lets the page read. A start sends a plain string and no header of
    its own, so that the browser asks no question before it (the door would not answer one). */
async function ask(path: string, send?: string): Promise<Answer | null> {
  try {
    const answer = await fetch(`${door}${path}`, { credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(8000), ...(send === undefined ? {} : { method: "POST", body: send }) });
    return { status: answer.status, body: await answer.json().catch(() => null) };
  } catch {
    return null;
  }
}
async function askState(): Promise<{ state: State; body: Record<string, unknown> } | null> {
  const answer = await ask("/state");
  const state = answer?.status === 200 ? readState(answer.body) : null;
  return state && { state, body: answer!.body as Record<string, unknown> };
}

/** What the door's answer means for the buttons. Without an answer, or with one that does not say open, there are none. */
function doorSays(state: State | null): void {
  clearTimeout(again);
  if (!state?.on) start.remove();
  else if (!start.isConnected) $("live").append(start);
  if (!state) return set("door", live.unreachable);
  if (!state.on) return set("door", live.closed);
  const running = state.state !== "free" && state.state !== "stuck";
  const wait = state.next - state.time;
  const free = state.state === "free" && state.left > 0 && wait <= 0 && !spent;
  for (const button of buttons) button.disabled = !free;
  set("door", spent ? live.yours : state.state === "stuck" ? live.stuck : running ? live.running : state.left === 0 ? live.used : wait > 0 ? live.soon(wait) : live.open(state.left));
  // Asked once more when the pause is over, not all along.
  if (!spent && state.state === "free" && state.left > 0 && wait > 0 && !following) again = setTimeout(() => void look(false), (wait + 1) * 1000);
}

/** Asks once how the arena stands, and watches the round that runs, if there is one. */
async function look(watch: boolean): Promise<void> {
  const told = await askState();
  doorSays(told?.state ?? null);
  const { state } = told ?? {};
  if (watch && state?.on && state.round && state.state !== "free" && state.state !== "stuck") void followRound(state.round, null);
}

function shareable(name: string, keep = true): void {
  if (!NAME.test(name)) return linked.remove();
  const query = `?round=${name}`;
  link.href = `${location.pathname}${query}`;
  stage.after(linked);
  if (keep) history.replaceState(null, "", `${query}${showing ? "&show" : ""}`);
}

const recordingOf = (name: string) => words.recording(day(lang, `${name.slice(0, 4)}-${name.slice(4, 6)}-${name.slice(6, 8)}T12:00:00Z`));
const onStage = (there: boolean) => {
  stage.hidden = !there;
  log.hidden = !there;
};

function leave(): void {
  following = 0;
  onStage(true);
  note("");
}

/** Watches one round until it has a verdict or is lost. attack: what was asked for, as long as the record does not name it. */
async function followRound(name: string, attack: string | null): Promise<void> {
  const mine = Date.now();
  following = mine;
  clearTimeout(again);
  note("");
  set("when", live.now);
  onStage(false);
  shareable(name);
  let failed = 0;
  const step = async (): Promise<void> => {
    if (following !== mine) return;
    if (document.hidden) return void setTimeout(step, EVERY);
    const told = await askState();
    let answer: Record<string, unknown> | null = null;
    let state = told?.state ?? null;
    const current = !!state && state.round === name && state.state !== "free" && state.state !== "stuck" && state.time - state.started < LONGEST;
    if (state?.round === name) answer = told!.body;
    else if (state) {
      // The arena has moved on: the round is asked for by its name.
      const found = await ask(`/rounds/${name}`);
      answer = found?.status === 200 ? (found.body as Record<string, unknown>) : found?.status === 404 ? {} : null;
    }
    if (following !== mine) return;
    if (!answer) {
      failed++;
      note(failed < PATIENCE ? live.news : live.gaveUp);
      if (failed < PATIENCE) setTimeout(step, EVERY);
      else doorSays(null);
      return;
    }
    failed = 0;
    doorSays(state);
    attack = typeof answer["attack"] === "string" && answer["attack"] !== "none" ? answer["attack"] : attack;
    const whole = { ...answer, attack };
    const round = roundOf(whole);
    const judged = !!answer["verdict"];
    const file = `${door}/rounds/${name}`;
    onStage(!!round);
    if (judged || !current) {
      following = 0;
      doorSays(state);
      if (round) {
        put(round, file, live.over);
        atEnd();
        note(judged ? "" : live.lost);
      } else {
        set("when", live.over);
        note(unplayed(whole) || steps(whole).some((one) => one.kind === "unready") ? live.unready : live.empty);
      }
      return;
    }
    if (round) draw(round, atNow(whole, round, state!), file, live.now);
    note(round ? "" : steps(whole).some((one) => one.kind === "unready") ? live.unready : live.starting);
    setTimeout(step, EVERY);
  };
  await step();
}

const steps = (answer: Record<string, unknown>) => (Array.isArray(answer["steps"]) ? answer["steps"] : []) as { kind?: unknown; at?: unknown }[];
/** How long the round has run, by the door's clock, so that a record that stands still shows as one. Never less than what is written. */
function atNow(answer: Record<string, unknown>, round: Round, state: State): number {
  const begin = steps(answer).find((one) => one.kind === "begin")?.at;
  return Math.max(lengthOf(round), typeof begin === "number" ? state.time * 1000 - begin : 0);
}

async function press(attack: string): Promise<void> {
  clearTimeout(again);
  for (const button of buttons) button.disabled = true;
  stopShow();
  note("");
  const answer = await ask("/start", JSON.stringify({ attack }));
  // Sent once. If nothing came back, the arena is asked how it stands, and nothing is sent again.
  const told = answer && startAnswer(answer.status, answer.body);
  if (told && "round" in told) {
    $("note").focus();
    return followRound(told.round, attack);
  }
  if (told?.refused === "yours") spent = true;
  note(!told ? live.noAnswer : { yours: "", day: "", busy: live.busy, off: live.off, trouble: live.trouble }[told.refused]);
  $("note").focus();
  await look(told?.refused === "busy");
}
/** The round that the address asks for: from the site's own recordings, or from the door. Of anything else it is said that it is not there. */
async function shared(name: string): Promise<void> {
  const otherwise = (why: string) => {
    note(why);
    if (!still.matches) go();
  };
  if (!NAME.test(name)) return otherwise(live.unknown);
  let file = `/arena/${name}.json`;
  let answer: unknown = await fetch(file).then((found) => (found.ok ? found.json() : null)).catch(() => null);
  if (!answer) {
    if (!asks) return otherwise(live.unknown);
    const found = await ask(`/rounds/${name}`);
    if (found?.status === 404) return otherwise(live.unknown);
    if (found?.status !== 200) return otherwise(live.unfetched);
    answer = found.body;
    file = `${door}/rounds/${name}`;
    // One without a verdict may still run.
    if (!(answer as { verdict?: unknown }).verdict) return followRound(name, null);
  }
  const round = roundOf(answer);
  if (!round) return otherwise(unplayed(answer) ? live.unplayed : live.unknown);
  put(round, file, recordingOf(name));
  shareable(name);
  if (!still.matches) go();
}

// The presentation: the three attacks that do damage, from recordings, one after the other. A round that really runs is only ever
// started by a person who presses its button.
let shows: string[] = [];
const nextButton = make("button", { type: "button", id: "arena-next", className: "press", onclick: () => next() }, live.next);
let waits: ReturnType<typeof setTimeout> | undefined;
function stopShow(): void {
  shows = [];
  clearTimeout(waits);
  nextButton.hidden = true;
}
function next(): void {
  clearTimeout(waits);
  const one = shows.shift();
  nextButton.hidden = shows.length === 0;
  if (one) void pick(one);
}
function present(): void {
  document.body.classList.add("arena-show");
  shows = ["off", "broken", "record"].flatMap((attack) => document.querySelector<HTMLInputElement>(`input[name=arena-round][data-attack="${attack}"]`)?.value ?? []);
  if (shows.length === 0) return;
  document.querySelector<HTMLInputElement>('input[name=arena-speed][value="4"]')!.checked = true;
  stage.before(make("div", { id: "arena-showing", className: "showing" }, make("p", {}, live.show), nextButton));
  heard.ended = () => {
    // For less motion nothing goes on by itself.
    if (!still.matches && shows.length > 0) waits = setTimeout(next, 4000);
  };
  next();
}

heard.chosen = (name) => {
  if (following) leave();
  note("");
  onStage(true);
  shareable(name);
};
// Who chooses by hand has ended the show.
document.querySelector("#arena-choose")?.addEventListener("change", stopShow);

void (async () => {
  let where = whereAt(location.hostname);
  if (where === "domain") {
    const copy = await fetch(location.pathname, { method: "HEAD" }).then((answer) => answer.headers.get("x-copy")).catch(() => null);
    where = copy === "aws" ? "aws" : "other";
  }
  // Another copy says where a live round can be started, with the address that was asked for.
  const asked = address.get("round");
  if (where !== "aws" && aws) {
    const there = `${aws}${asked && NAME.test(asked) ? `?round=${asked}` : ""}`;
    $("live").append(make("p", { id: "arena-elsewhere", className: "elsewhere" }, `${live.elsewhere} `, make("a", { href: there }, live.there)));
  }
  asks = !!door && where === "aws";
  if (asked === null && showing) present();
  if (asked !== null) await shared(asked);
  else {
    const first = document.querySelector<HTMLInputElement>("input[name=arena-round]:checked");
    if (first) shareable(first.value, false);
  }
  if (asks) await look(asked === null && !showing);
})();
