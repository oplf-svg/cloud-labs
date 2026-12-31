// Moves the stage. It asks what is seen at a moment (view.ts) and shows that; a message flies only when the record says that it was sent.
// Everything is set as text, never as HTML.
import { ARENA } from "../text/arena.ts";
import type { Lang } from "../text/types.ts";
import { colon } from "../text/typeset.ts";
import { lengthOf } from "./frame.ts";
import { roundOf, type Round } from "./record.ts";
import { STRIP, say, view } from "./view.ts";

const lang = (document.documentElement.lang in ARENA ? document.documentElement.lang : "en") as Lang;
const words = ARENA[lang];
const $ = <T extends HTMLElement>(id: string) => document.querySelector<T>(`#arena-${id}`)!;
const stage = document.querySelector<HTMLElement>("#arena")!;
const [play, skip, place, air] = [$<HTMLButtonElement>("play"), $<HTMLButtonElement>("skip"), $<HTMLInputElement>("place"), $("air")];
export const still = matchMedia("(prefers-reduced-motion: reduce)");
/** What live.ts wants to hear of: that another round was put on the stage, and that a play has come to its end. */
export const heard: { chosen: (id: string) => void; ended: () => void } = { chosen: () => {}, ended: () => {} };
/** How long before the attack a recording begins: long enough to see that all is well. */
const BEFORE = 5000;
/** At most so many messages fly for one look. Sent ten times, there are more. */
const FLOCK = 10;

let round: Round;
let end = 0;
let now = 0;
let playing = false;
let last = 0;
let shown = "";

const set = (id: string, text: string) => {
  const element = $(id);
  if (element.textContent !== text) element.textContent = text;
};
const speed = () => Number(document.querySelector<HTMLInputElement>("input[name=arena-speed]:checked")!.value);

/** The word beside the line of the attack. */
function mark(at: number): HTMLElement {
  const element = document.createElement("b");
  element.textContent = words.strip.attack;
  element.style.insetInlineStart = `${(at / 1000 / STRIP.width) * 100}%`;
  return element;
}

/** One message on its way: through to the store, or back to where it came from. */
function fly(taken: boolean, late: number): void {
  const dot = document.createElement("i");
  if (!taken) dot.className = "no";
  // Not seen until it sets out.
  dot.style.opacity = "0";
  air.append(dot);
  // The middles of the three stations.
  const [from, middle, to] = [".sender", ".server", ".store"].map((name) => {
    const [box, ground] = [stage.querySelector(name)!.getBoundingClientRect(), air.getBoundingClientRect()];
    return `translateX(${box.left + box.width / 2 - ground.left}px)`;
  });
  const flight = dot.animate({ transform: [from!, middle!, taken ? to! : from!], opacity: [1, 1, 1] }, { duration: 700 / Math.sqrt(speed()), delay: late, easing: taken ? "linear" : "ease-out", fill: "forwards" });
  flight.onfinish = flight.oncancel = () => dot.remove();
}

function draw(): void {
  const seen = view(round, now, words);
  stage.dataset["server"] = seen.frame.server;
  set("now", seen.now);
  set("server", seen.server);
  set("waiting", seen.waiting);
  set("store", seen.store);
  set("healer", seen.healer);
  set("clock", seen.clock);
  $("good").setAttribute("d", seen.line.good);
  $("bad").setAttribute("d", seen.line.bad);
  $("attack").setAttribute("d", seen.line.attack);
  $("healer-marks").setAttribute("d", seen.line.healer);
  for (const [number, cell] of [...$("cells").children].entries()) {
    cell.classList.toggle("in", seen.frame.accepted.has(number));
    cell.classList.toggle("changed", seen.frame.changed === number);
  }
  const pile = $("pile");
  const height = Math.min(seen.frame.waiting, 56);
  while (pile.childElementCount > height) pile.lastElementChild!.remove();
  while (pile.childElementCount < height) pile.append(document.createElement("i"));
  $("marks").replaceChildren(...seen.frame.events.flatMap((event) => (event.kind === "attack" ? [mark(event.at)] : [])));
  $("verdict").hidden = !seen.verdict;
  stage.dataset["result"] = seen.verdict?.kind ?? "";
  if (seen.verdict) {
    set("verdict-text", seen.verdict.text.join(" "));
  }
  const second = now >= end ? Number(place.max) : Math.floor(now / 1000);
  place.value = String(second);
  place.setAttribute("aria-valuetext", `${words.controls.second(second)}${colon(lang)}${seen.now}`);
}

/** Draws only when something new was written down, or a second has passed: not sixty times a second. */
function show(): void {
  const key = `${Math.floor(now / 1000)} ${round.seconds.filter(({ at }) => at <= now).length} ${round.healer.filter(({ at }) => at <= now).length} ${now >= end}`;
  if (key === shown) return;
  shown = key;
  draw();
}

function button(): void {
  play.textContent = playing ? words.controls.pause : now >= end ? words.controls.again : words.controls.play;
  // Who pressed it is not left without a place on the page.
  if (now >= end && document.activeElement === skip) play.focus();
  skip.disabled = now >= end;
}

function tick(time: number): void {
  if (!playing) return;
  // A tab that was hidden comes back where it was, and does not jump. The first picture can carry a time from before the start.
  const before = now;
  now = Math.min(end, now + Math.max(0, Math.min(time - last, 250)) * speed());
  last = time;
  if (!still.matches) {
    for (const { at, taken, refused, waiting } of round.seconds) {
      if (at <= before || at > now) continue;
      taken.slice(0, FLOCK).forEach((_, i) => fly(true, i * 60));
      // With nothing waiting it was only asked whether it is there, and no message was refused.
      if (refused && waiting > 0) fly(false, 0);
    }
  }
  show();
  if (now >= end) {
    stop();
    heard.ended();
  } else requestAnimationFrame(tick);
}

function stop(): void {
  playing = false;
  button();
}

const start = () => Math.max(0, (round.attacked ?? 0) - BEFORE);

export function go(): void {
  if (now >= end) now = start();
  playing = true;
  last = performance.now();
  button();
  show();
  requestAnimationFrame(tick);
}

function words_(): void {
  $("log").replaceChildren(
    ...view(round, Infinity, words).frame.events.map((event) => {
      const row = document.createElement("tr");
      const [second, what] = [document.createElement("th"), document.createElement("td")];
      second.scope = "row";
      second.textContent = String(Math.floor(event.at / 1000));
      what.textContent = say(event, round, words);
      row.append(second, what);
      return row;
    }),
  );
}

function open(next: Round): void {
  running = false;
  // What was still to fly belongs to what was on the stage.
  air.replaceChildren();
  round = next;
  end = lengthOf(round);
  now = start();
  shown = "";
  place.max = String(Math.ceil(end / 1000));
  words_();
  show();
  button();
}

play.addEventListener("click", () => (playing ? stop() : go()));
// Once all is healed, the judge still waits for the last messages. Nobody has to wait along.
skip.addEventListener("click", () => {
  now = end;
  show();
  stop();
});
place.addEventListener("input", () => {
  stop();
  now = Math.min(end, Number(place.value) * 1000);
  show();
  button();
});
/** Puts a round on the stage that is not the one that was chosen: the radios then hold none. */
export function put(next: Round, file: string, label: string): void {
  unchoose();
  stop();
  release();
  $<HTMLAnchorElement>("file").href = file;
  when.textContent = label;
  open(next);
}

/** To after the last thing that was written, for a round that is over. */
export function atEnd(): void {
  // Also what nobody wrote down any more shows as that, and not as the last thing that was.
  now = Infinity;
  shown = "";
  show();
  button();
}

/** A round that runs: what is written down so far, and at most up to `at`. Nothing is played, so nothing is drawn that is not written. */
export function follow(next: Round, at: number, file: string, label: string, wait: number): void {
  const before = running ? round.seconds.length : next.seconds.length;
  if (!running) {
    unchoose();
    stop();
    controls(false);
    running = true;
  }
  // Nothing is put back to its start between two answers, so what a screen reader is told changes only when the record does.
  round = next;
  end = lengthOf(round);
  place.max = String(Math.ceil(end / 1000));
  $<HTMLAnchorElement>("file").href = file;
  if (when.textContent !== label) when.textContent = label;
  words_();
  now = at;
  shown = "";
  show();
  if (still.matches) return;
  // The seconds that are new since the last answer, one after the other over the time until the next. Only what is written flies.
  const fresh = next.seconds.slice(before).slice(-wait / 1000);
  fresh.forEach(({ taken, refused, waiting }, second) => {
    const late = (second / fresh.length) * wait;
    taken.slice(0, FLOCK).forEach((_, i) => fly(true, late + i * 60));
    if (refused && waiting > 0) fly(false, late);
  });
}

/** No radio holds what is on the stage, and a choice that is still on its way must not come down on it. */
function unchoose(): void {
  asked++;
  const checked = chosen();
  if (checked) checked.checked = false;
  onStage = "";
}

/** Whether the stage follows a round that runs. */
let running = false;
export function release(): void {
  running = false;
  controls(true);
}

/** The buttons and the slider belong to a recording. */
function controls(there: boolean): void {
  $("controls").hidden = !there;
  place.hidden = !there;
}

const choose = document.querySelector<HTMLFieldSetElement>("#arena-choose");
const chosen = () => choose?.querySelector<HTMLInputElement>("input:checked");
const when = document.querySelector<HTMLElement>("#arena-when")!;
let asked = 0;
let onStage = chosen()?.value ?? "";
choose?.addEventListener("change", () => void pick(chosen()!.value));
/** Fetches one of the rounds that the radios offer, and puts it on the stage. */
export async function pick(choice: string): Promise<void> {
  const radio = choose!.querySelector<HTMLInputElement>(`input[value="${choice}"]`)!;
  radio.checked = true;
  const [{ dataset }, mine] = [radio, ++asked];
  let next: Round | null = null;
  try {
    const answer = await fetch(`/arena/${choice}.json`, { signal: AbortSignal.timeout(8000) });
    if (answer.ok) next = roundOf(await answer.json());
  } catch {
    // Said below, as for every other round that does not come.
  }
  // The reader may have chosen again in the meantime.
  if (mine !== asked) return;
  if (!next) {
    const before = choose!.querySelector<HTMLInputElement>(`input[value="${onStage}"]`);
    if (before) before.checked = true;
    else radio.checked = false;
    when.textContent = words.controls.failed;
    return;
  }
  stop();
  controls(true);
  heard.chosen(choice);
  onStage = choice;
  $<HTMLAnchorElement>("file").href = `/arena/${choice}.json`;
  when.textContent = dataset["when"] ?? "";
  open(next);
  // On a phone the stage stands below the attacks, and nobody would see it begin. The attacks stay in sight.
  if (stage.getBoundingClientRect().top > innerHeight / 2) choose!.scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "start" });
  if (!still.matches) go();
}
if (choose) choose.hidden = false;

open(roundOf(JSON.parse(document.querySelector("#arena-data")!.textContent!))!);
controls(true);
// It begins by itself once it is seen, but not for somebody who asked for less motion. With a round or a show in the address,
// live.ts says what begins.
const address = new URLSearchParams(location.search);
if (!still.matches && !address.has("round") && !address.has("show")) {
  const watch = new IntersectionObserver((seen) => {
    if (!seen.some(({ isIntersecting }) => isIntersecting)) return;
    watch.disconnect();
    if (now === start() && !place.hidden) go();
  }, { threshold: 0.3 });
  watch.observe(stage);
}
