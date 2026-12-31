// A round that runs now, a round with an address of its own, and the presentation (?show). Everything that is drawn comes from a
// round's record (record.ts); where there is none, or no news, the page says that and draws nothing in its place.
import { ARENA } from "../text/arena.ts";
import { day } from "../text/paths.ts";
import type { Lang } from "../text/types.ts";
import { NAME, readState, startAnswer, whereAt, type State } from "./door.ts";
import { lengthOf } from "./frame.ts";
import { atEnd, follow as draw, go, heard, pick, put, release, still } from "./player.ts";
import { ATTACKS, roundOf, unplayed, type Round } from "./record.ts";

const lang = (document.documentElement.lang in ARENA ? document.documentElement.lang : "en") as Lang;
const words = ARENA[lang];
const live = words.live;
const $ = <T extends HTMLElement>(id: string) => document.querySelector<T>(`#arena-${id}`)!;
const stage = document.querySelector<HTMLElement>("#arena")!;
const log = document.querySelector<HTMLElement>("#arena-log")!.closest<HTMLElement>(".part")!;
const address = new URLSearchParams(location.search);
const showing = address.has("show");
const { start: startAt, read: readAt, aws } = $("live").dataset;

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

/** While a round runs, the arena is asked this often, and only while the tab is seen: calls of the door switch the arena off if they are too many. */
const EVERY = 2000;
/** So many answers that do not come, and the page stops asking. */
const PATIENCE = 5;
/** So long after a round began, an answer that does not know it says nothing about it. Milliseconds. */
const UNHEARD = 30 * 1000;
/** A round's parts have their leases for less than this (arena/parts/common.py). So after it, no verdict will come. Seconds. */
const LONGEST = 600;

/** This page reads only on the copy on AWS and with an address to read from, and offers a start only if it can read and has one
    to start at. */
let reads = false;
let starts = false;
/** How often the page has asked again by itself how the arena stands, while no round could be started. */
let reasked = 0;
const MOST_REASKED = 30;
/** This visitor has had their share of the day. */
let spent = false;
let following = 0;
let again: ReturnType<typeof setTimeout> | undefined;

const set = (id: string, text: string) => {
  if ($(id).textContent !== text) $(id).textContent = text;
};
const note = (text: string) => set("note", text);

interface Answer { status: number; body: unknown }
/** One call of one of the arena's addresses, or null if nothing came that a browser lets the page read. A start sends a plain string and no header of
    its own, so that the browser asks no question before it (the door would not answer one). */
async function ask(address: string, send?: string): Promise<Answer | null> {
  try {
    const answer = await fetch(address, { credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(8000), ...(send === undefined ? {} : { method: "POST", body: send }) });
    return { status: answer.status, body: await answer.json().catch(() => null) };
  } catch {
    return null;
  }
}
async function askState(): Promise<{ state: State; body: Record<string, unknown> } | null> {
  const answer = await ask(`${readAt}/state`);
  const state = answer?.status === 200 ? readState(answer.body) : null;
  return state && { state, body: answer!.body as Record<string, unknown> };
}

/** What an answer to /state means for the buttons. Without one, or with one that does not say open, or where nothing can be
    started at, there are none. over: a round that has just come to its end, though the arena may still put things back. */
function doorSays(state: State | null, over?: string): void {
  clearTimeout(again);
  const open = !!state?.on && starts;
  if (!open) start.remove();
  else if (!start.isConnected) $("live").append(start);
  if (!state) return set("door", live.unreachable);
  if (!open) return set("door", following ? live.shut : live.closed);
  const wait = state.next - state.time;
  const busy = state.state !== "free" && state.state !== "stuck" && !(state.round === over && wait > 0);
  const free = state.state === "free" && state.left > 0 && wait <= 0 && !spent;
  for (const button of buttons) button.disabled = !free;
  set("door", spent ? live.yours : state.state === "stuck" ? live.stuck : busy ? live.running : state.left === 0 ? live.used : wait > 0 ? live.soon(wait) : live.open(state.left));
  if (free) reasked = 0;
  // Asked again when the pause is over, not all along, and not for ever.
  else if (!spent && state.state !== "stuck" && state.left > 0 && !following && reasked++ < MOST_REASKED) again = setTimeout(() => void look(false), (wait > 0 ? wait + 1 : 10) * 1000);
}

/** Asks once how the arena stands, and watches the round that runs, if there is one. why: what goes on standing above it. */
async function look(watch: boolean, why = ""): Promise<void> {
  const told = await askState();
  doorSays(told?.state ?? null);
  const { state } = told ?? {};
  if (watch && state?.on && state.round && state.state !== "free" && state.state !== "stuck") void followRound(state.round, null, why);
}

function shareable(name: string, keep = true): void {
  if (!NAME.test(name)) return linked.remove();
  const query = `?round=${name}`;
  link.href = `${location.pathname}${query}`;
  stage.after(linked);
  // A show keeps its own address, so that it starts again when it is loaded again.
  if (keep && !showing) history.replaceState(null, "", query);
}

const recordingOf = (name: string) => words.recording(day(lang, `${name.slice(0, 4)}-${name.slice(4, 6)}-${name.slice(6, 8)}T12:00:00Z`));
const onStage = (there: boolean) => {
  stage.hidden = !there;
  log.hidden = !there;
};

/** Stops watching, because the reader has chosen something else. */
function leave(): void {
  following = 0;
  release();
  onStage(true);
  note("");
}

/** Watches one round until it has a verdict or is lost. attack: what was asked for, as long as the record does not name it. why:
    what goes on standing above it. */
async function followRound(name: string, attack: string | null, why = ""): Promise<void> {
  const mine = Date.now();
  const since = performance.now();
  // What was on the stage, to be put back if nothing of this round can ever be drawn.
  const before = $("when").textContent!;
  let drawn = false;
  following = mine;
  clearTimeout(again);
  note(why);
  set("when", "");
  onStage(false);
  shareable(name);
  const restore = () => {
    onStage(true);
    set("when", before);
    // The address is the one of what is back on the stage, if that has one.
    shareable(document.querySelector<HTMLInputElement>("input[name=arena-round]:checked")?.value ?? "", false);
  };
  let failed = 0;
  const step = async (): Promise<void> => {
    if (following !== mine) return;
    if (document.hidden) return void setTimeout(step, EVERY);
    const told = await askState();
    let answer: Record<string, unknown> | null = null;
    const state = told?.state ?? null;
    if (state?.round === name) answer = told!.body;
    else if (state) {
      // The arena has moved on: the round is asked for by its name.
      const found = await ask(`${readAt}/rounds/${name}`);
      answer = found?.status === 200 ? (found.body as Record<string, unknown>) : found?.status === 404 ? {} : null;
    }
    if (following !== mine) return;
    if (!state || !answer) {
      if (++failed < PATIENCE) {
        note(live.news);
        return void setTimeout(step, EVERY);
      }
      following = 0;
      start.remove();
      set("door", "");
      if (drawn) set("when", "");
      else restore();
      return note(live.gaveUp);
    }
    failed = 0;
    attack = typeof answer["attack"] === "string" && answer["attack"] !== "none" ? answer["attack"] : attack;
    const whole = { ...answer, attack };
    const round = roundOf(whole);
    const judged = !!answer["verdict"];
    const current = state.round === name && state.state !== "free" && state.state !== "stuck" && state.time - state.started < LONGEST;
    // A young round may not be known yet to every copy of the reader: each keeps what it read for a moment.
    const unheard = !judged && state.round !== name && state.time - begunAt(name) < UNHEARD / 1000 && performance.now() - since < UNHEARD;
    const file = `${readAt}/rounds/${name}`;
    if (judged || (!current && !unheard)) {
      following = 0;
      doorSays(state, name);
      if (round) {
        onStage(true);
        put(round, file, live.over);
        atEnd();
        note(judged ? why : live.lost);
      } else {
        restore();
        note(unplayed(whole) || steps(whole).some((one) => one.kind === "unready") ? live.unready : live.empty);
      }
      return;
    }
    if (!unheard) doorSays(state);
    if (round) {
      drawn = true;
      onStage(true);
      draw(round, atNow(whole, round, state), file, live.now);
      note(why);
    } else {
      if (current) set("when", live.now);
      note(steps(whole).some((one) => one.kind === "unready") ? live.unready : live.starting);
    }
    setTimeout(step, EVERY);
  };
  await step();
}

/** When a round began, by its name, in seconds. */
const begunAt = (name: string) => Date.parse(`${name.slice(0, 4)}-${name.slice(4, 6)}-${name.slice(6, 8)}T${name.slice(9, 11)}:${name.slice(11, 13)}:${name.slice(13, 15)}Z`) / 1000;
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
  const answer = await ask(`${startAt}/start`, JSON.stringify({ attack }));
  // Sent once. If nothing came back, the arena is asked how it stands, and nothing is sent again.
  const told = answer && startAnswer(answer.status, answer.body);
  if (told && "round" in told) {
    $("note").focus();
    return followRound(told.round, attack);
  }
  if (told?.refused === "yours") spent = true;
  const why = !told ? live.noAnswer : { yours: "", day: "", busy: live.busy, off: live.off, trouble: live.trouble }[told.refused];
  note(why);
  if (why) $("note").focus();
  // Whose round runs after no answer, nobody here knows; it is shown all the same.
  await look(!told || told.refused === "busy", why);
  // Of a share that is used up, the line below the stage says why: the reader is taken there.
  if (!why) $("door").focus();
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
    if (!reads) return otherwise(live.unknown);
    const found = await ask(`${readAt}/rounds/${name}`);
    if (found?.status === 404) return otherwise(live.unknown);
    if (found?.status !== 200) return otherwise(live.unfetched);
    answer = found.body;
    file = `${readAt}/rounds/${name}`;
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
// Who chooses by hand has ended the show, and stops watching at once: the chosen round may be slow to come.
document.querySelector("#arena-choose")?.addEventListener("change", () => {
  stopShow();
  if (!following) return;
  leave();
  void look(false);
});

void (async () => {
  let where = whereAt(location.hostname);
  if (where === "domain") {
    const copy = await fetch(location.pathname, { method: "HEAD" }).then((answer) => answer.headers.get("x-copy")).catch(() => null);
    where = copy === "aws" ? "aws" : "other";
  }
  // Another copy says where a live round can be started, with the address that was asked for.
  const asked = address.get("round");
  if (where !== "aws" && aws) {
    // Whether the arena is open, this copy cannot know.
    $("door").remove();
    const there = `${aws}${asked && NAME.test(asked) ? `?round=${asked}` : ""}`;
    $("live").append(make("p", { id: "arena-elsewhere", className: "elsewhere" }, `${live.elsewhere} `, make("a", { href: there }, live.there)));
  }
  reads = !!readAt && where === "aws";
  starts = reads && !!startAt;
  if (asked === null && showing) present();
  if (asked !== null) await shared(asked);
  else {
    const first = document.querySelector<HTMLInputElement>("input[name=arena-round]:checked");
    if (first) shareable(first.value, false);
  }
  if (reads) await look(asked === null && !showing);
})();
