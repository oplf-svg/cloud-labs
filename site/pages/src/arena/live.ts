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

/** While a round runs, the arena is asked this often, a little sooner or later each time so that pages do not all ask together,
    and only while the tab is seen. */
const EVERY = 10 * 1000;
/** While no answer comes, the page waits twice as long each time, up to this. It goes on asking. */
const LONGEST_WAIT = 60 * 1000;
/** /state may be a file written a while ago: about every second while a round runs, and about once a minute while none does.
    Older than this, it does not say how things stand now. Seconds. */
const STALE_RUNNING = 30;
const STALE_IDLE = 180;
/** An answer is a few thousand bytes. A longer one than this is not read. */
const MOST_BYTES = 500_000;
/** So long after a round began, an answer that does not know it says nothing about it. Milliseconds. */
const UNHEARD = 30 * 1000;
/** A round's parts have their leases for less than this (arena/parts/common.py), so a name older than this is of no round that
    still runs. Seconds. */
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
/** How far the site's clock is from the reader's, in seconds: a reader's may be wrong. */
let skew = 0;
/** Now, in seconds. */
const today = () => Date.now() / 1000 + skew;
/** How often in a row /state has not answered. */
let missed = 0;
/** The reader has chosen something: nothing that runs takes its place by itself any more. */
let chose = false;
let again: ReturnType<typeof setTimeout> | undefined;

const set = (id: string, text: string) => {
  if ($(id).textContent !== text) $(id).textContent = text;
};
const note = (text: string) => set("note", text);
const soon = (failed: number) => Math.min(EVERY * 2 ** Math.max(0, failed - 1), LONGEST_WAIT) * (0.8 + 0.4 * Math.random());
/** Comes when the tab is seen: a hidden one asks nothing. */
const seen = () =>
  new Promise<void>((done) => {
    if (!document.hidden) return done();
    const look = () => {
      if (document.hidden) return;
      document.removeEventListener("visibilitychange", look);
      done();
    };
    document.addEventListener("visibilitychange", look);
  });

/** The answer's JSON, or null if it is none, or longer than an answer of the arena can be. */
async function jsonOf(answer: Response): Promise<unknown> {
  const reader = answer.body?.getReader();
  if (!reader) return null;
  const decoder = new TextDecoder();
  let text = "";
  for (let size = 0; ; ) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MOST_BYTES) {
      await reader.cancel();
      return null;
    }
    text += decoder.decode(value, { stream: true });
  }
  try {
    return JSON.parse(text + decoder.decode());
  } catch {
    return null;
  }
}

const isObject = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);
/** Whether an answer has the outline of a round: anything else counts as no answer. */
const isRound = (value: unknown): value is Record<string, unknown> =>
  isObject(value) && Array.isArray(value["steps"]) && value["steps"].every(isObject) && (value["healer"] === undefined || (Array.isArray(value["healer"]) && value["healer"].every(isObject))) && (value["verdict"] === null || value["verdict"] === undefined || isObject(value["verdict"]));

/** page: a web page came, which is how an address that gives out files may say that it has none of that name. */
interface Answer { status: number; body: unknown; page: boolean }
/** One call of one of the arena's addresses, or null if nothing came that a browser lets the page read. A start sends a plain string and no header of
    its own, so that the browser asks no question before it (the door would not answer one). */
async function ask(address: string, send?: string): Promise<Answer | null> {
  try {
    const answer = await fetch(address, { credentials: "omit", cache: "no-store", signal: AbortSignal.timeout(8000), ...(send === undefined ? {} : { method: "POST", body: send }) });
    return { status: answer.status, body: await jsonOf(answer), page: !!answer.headers.get("content-type")?.includes("text/html") };
  } catch {
    return null;
  }
}
/** Without the right to list, a bucket says "denied" for a file that is not there. */
const noSuch = (found: Answer | null) => !!found && (found.page || found.status === 403 || found.status === 404);
/** Whether a round has the arena, as far as this was told. */
const taken = (state: State) => state.state !== "free" && state.state !== "stuck";
/** Its time has run out, and no verdict stands: it was interrupted, whatever comes of it. */
const lapsed = (state: State, body: Record<string, unknown>) => taken(state) && !body["verdict"] && today() > state.lease;

/** late: what was told is too old to say how things stand now. */
type Told = State & { late: boolean; lapsed: boolean };
async function askState(): Promise<{ state: Told; body: Record<string, unknown> } | null> {
  await seen();
  const answer = await ask(`${readAt}/state`);
  const read = answer && !answer.page && answer.status === 200 ? readState(answer.body) : null;
  if (!read) return null;
  const late = today() - read.written > (taken(read) ? STALE_RUNNING : STALE_IDLE);
  const body = answer!.body as Record<string, unknown>;
  return { state: { ...read, late, lapsed: lapsed(read, body) }, body };
}

/** What an answer to /state means for the buttons. Without one, or with one that does not say open, or where nothing can be
    started at, there are none. over: a round that has just come to its end, though the arena may still put things back. */
function doorSays(state: Told | null, over?: string): void {
  clearTimeout(again);
  const open = !!state?.on && !state.late && starts;
  if (!open) start.remove();
  else if (!start.isConnected) $("live").append(start);
  if (!state) return set("door", live.unreachable);
  if (state.on && state.late) return set("door", live.stale);
  if (!open) return set("door", following ? live.shut : live.closed);
  const wait = state.next - Math.max(state.written, Math.floor(today()));
  const busy = taken(state) && !(state.round === over && wait > 0);
  const free = state.state === "free" && state.left > 0 && wait <= 0 && !spent;
  for (const button of buttons) button.disabled = !free;
  set("door", spent ? live.yours : state.state === "stuck" || state.lapsed ? live.stuck : busy ? live.running : state.left === 0 ? live.used : wait > 0 ? live.soon(wait) : live.open(state.left));
  if (free) reasked = 0;
  // Asked again when the pause is over, not all along, and not for ever.
  else if (!spent && state.state !== "stuck" && state.left > 0 && !following && reasked++ < MOST_REASKED) again = setTimeout(() => void look(false), (wait > 0 ? wait + 1 : 10) * 1000);
}

/** Asks once how the arena stands, and watches the round that runs, if there is one. why: what goes on standing above it. */
async function look(watch: boolean, why = ""): Promise<void> {
  const told = await askState();
  // A round that is watched by now says these things itself.
  if (following) return;
  doorSays(told?.state ?? null);
  if (!told || (told.state.on && told.state.late)) {
    again = setTimeout(() => void look(watch, why), soon(++missed));
    return;
  }
  missed = 0;
  const { state } = told;
  if (watch && !chose && state.on && state.round && taken(state)) void followRound(state.round, null, why);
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
  let restored = false;
  /** The address has no round of this name. */
  let missing = false;
  const step = async (): Promise<void> => {
    if (following !== mine) return;
    const told = await askState();
    let answer: Record<string, unknown> | null = null;
    const state = told?.state ?? null;
    if (state?.round === name) answer = isRound(told!.body) ? told!.body : null;
    else if (state) {
      // The arena has moved on: the round is asked for by its name.
      const found = await ask(`${readAt}/rounds/${name}`);
      missing = noSuch(found);
      // What was drawn was there: a file that is not to be had now says nothing against it.
      answer = missing ? (drawn ? null : { steps: [] }) : found?.status === 200 && isRound(found.body) ? found.body : null;
    }
    if (following !== mine) return;
    const interrupted = !!state && state.round === name && state.lapsed;
    // Of something old, only a verdict is still true, and that a round's time has run out.
    if (!state || !answer || (state.late && !answer["verdict"] && !interrupted)) {
      // No news: what was drawn stays and is not called live, and where nothing was, the recording comes back.
      start.remove();
      set("door", "");
      if (drawn) set("when", "");
      else {
        restore();
        restored = true;
      }
      note(drawn ? live.news : live.unfetched);
      return void setTimeout(step, soon(++failed));
    }
    failed = 0;
    if (restored) {
      restored = false;
      onStage(false);
      set("when", "");
      shareable(name);
    }
    attack = typeof answer["attack"] === "string" && answer["attack"] !== "none" ? answer["attack"] : attack;
    const whole = { ...answer, attack };
    const round = roundOf(whole);
    const judged = !!answer["verdict"];
    const current = state.round === name && taken(state) && !interrupted;
    // A young round may not be known yet to every copy of the reader: each keeps what it read for a moment.
    const unheard = !judged && state.round !== name && today() - begunAt(name) < UNHEARD / 1000 && performance.now() - since < UNHEARD;
    const file = `${readAt}/rounds/${name}`;
    if (judged || (!current && !unheard)) {
      following = 0;
      doorSays(state, name);
      // What was said of the door may be old: it is asked again.
      if (state.on && state.late) again = setTimeout(() => void look(false), soon(++missed));
      if (round) {
        onStage(true);
        put(round, file, live.over);
        atEnd();
        note(judged ? why : interrupted ? live.interrupted : live.lost);
      } else {
        restore();
        note(interrupted ? live.interrupted : missing ? live.unknown : unplayed(whole) || steps(whole).some((one) => one.kind === "unready") ? live.unready : live.empty);
      }
      return;
    }
    if (!unheard) doorSays(state);
    if (round) {
      drawn = true;
      onStage(true);
      draw(round, atNow(whole, round, state), file, live.now, EVERY);
      note(why);
    } else {
      if (current) set("when", live.now);
      note(steps(whole).some((one) => one.kind === "unready") ? live.unready : live.starting);
    }
    setTimeout(step, soon(0));
  };
  await step();
}

/** When a round began, by its name, in seconds. */
const begunAt = (name: string) => Date.parse(`${name.slice(0, 4)}-${name.slice(4, 6)}-${name.slice(6, 8)}T${name.slice(9, 11)}:${name.slice(11, 13)}:${name.slice(13, 15)}Z`) / 1000;
const steps = (answer: Record<string, unknown>) => (Array.isArray(answer["steps"]) ? answer["steps"] : []) as { kind?: unknown; at?: unknown }[];
/** How long the round has run, by the door's clock, so that a record that stands still shows as one. Never less than what is written. */
function atNow(answer: Record<string, unknown>, round: Round, state: State): number {
  const begin = steps(answer).find((one) => one.kind === "begin")?.at;
  return Math.max(lengthOf(round), typeof begin === "number" ? state.written * 1000 - begin : 0);
}

async function press(attack: string): Promise<void> {
  clearTimeout(again);
  chose = false;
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
  let answer: unknown = await fetch(file, { signal: AbortSignal.timeout(8000) }).then((found) => (found.ok ? found.json() : null)).catch(() => null);
  if (!answer) {
    if (!reads) return otherwise(live.unknown);
    const found = await ask(`${readAt}/rounds/${name}`);
    // A round that has just begun may have no file yet.
    if (noSuch(found)) return Math.abs(today() - begunAt(name)) < LONGEST ? followRound(name, null) : otherwise(live.unknown);
    // An answer that did not come, or is none: watching asks again.
    if (found?.status !== 200 || !isRound(found.body)) return followRound(name, null);
    answer = found.body;
    file = `${readAt}/rounds/${name}`;
    // One without a verdict may still run.
    if (!found.body["verdict"]) return followRound(name, null);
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
  // What it says of the stage is not true of what comes now.
  document.querySelector("#arena-showing")?.remove();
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
  chose = true;
  if (!following) return;
  leave();
  void look(false);
});

void (async () => {
  let where = whereAt(location.hostname);
  if (where === "domain") {
    const copy = await fetch(location.pathname, { method: "HEAD", signal: AbortSignal.timeout(8000) }).then((answer) => answer.headers.get("x-copy")).catch(() => null);
    where = copy === "aws" ? "aws" : "other";
  }
  // The site's own clock, from a file of its own. Without one, the reader's counts.
  if (readAt && where === "aws") {
    const head = await fetch(location.pathname, { method: "HEAD", cache: "no-store", signal: AbortSignal.timeout(8000) }).catch(() => null);
    const told = Date.parse(head?.headers.get("date") ?? "") / 1000 + Number(head?.headers.get("age") ?? 0);
    if (Number.isFinite(told)) skew = told - Date.now() / 1000;
  }
  // Another copy says where a live round can be started, with the address that was asked for.
  const asked = address.get("round");
  // Without both addresses the arena is closed, and every copy says so. With them, another copy cannot know how it stands.
  if (where !== "aws" && aws && readAt && startAt) {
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
