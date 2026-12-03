// Asks while /live/ is open and visible, never while the tab is hidden. On the copy on Azure or on AWS it asks that cloud's own
// receiver every ten seconds (L1, receiver.ts), and GitHub's API only when the receiver does not answer. On any other address,
// and after the receiver failed, it asks GitHub: once at once, then every two minutes, since GitHub allows 60 questions an
// hour to an address without a sign-in and caches its answer for a minute. What either sends goes through the same filter
// as the copy, and is set as text, never as HTML.
import type { Lang, SiteWords } from "../text/types.ts";
import { RUNS_URL, WORKFLOWS_URL, filterRuns, filterWorkflows, isFull, type Expected } from "./feed.ts";
import { PATH, RECEIVER_EVERY, filterLive, isFullLive, readAtOf, receiverFor } from "./receiver.ts";
import { colon } from "../text/typeset.ts";
import { WORDS } from "../text/words.ts";
import { change, stamp, view, type Answer, type DayRows, type Row } from "./view.ts";

const lang = (document.documentElement.lang in WORDS ? document.documentElement.lang : "en") as Lang;
const words = WORDS[lang];
const live = words.live;
const data = JSON.parse(document.querySelector("#live-data")!.textContent!) as { expected: Expected[]; copy: Answer };
const $ = (id: string) => document.querySelector<HTMLElement>(`#${id}`)!;

/** How long the page waits between two questions, and at most after GitHub asked it to wait. */
export const EVERY = 2 * 60 * 1000;
const LONGEST = 60 * 60 * 1000;
/** How long one question may take before it counts as no connection. */
export const PATIENCE = 20 * 1000;

type Why = keyof SiteWords["live"]["why"];
class Refused extends Error {
  constructor(readonly why: Why, readonly until = 0) {
    super(why);
  }
}

async function get(url: string): Promise<unknown> {
  // The whole question, answer and body, may take PATIENCE at most; then it counts as no connection.
  const stop = new AbortController();
  const late = setTimeout(() => stop.abort(), PATIENCE);
  try {
    let answer: Response;
    try {
      answer = await fetch(url, { credentials: "omit", referrerPolicy: "no-referrer", cache: "no-cache", signal: stop.signal });
    } catch {
      throw new Refused("network");
    }
    if (answer.status === 403 || answer.status === 429) {
      // GitHub lets a page read both: when its limit ends, and how many seconds to wait. The end counts only when the limit refused.
      const reset = answer.headers.get("x-ratelimit-remaining") === "0" ? (answer.headers.get("x-ratelimit-reset") ?? "") : "";
      const after = answer.headers.get("retry-after") ?? "";
      throw new Refused("limit", Math.max(/^\d{1,12}$/.test(reset) ? Number(reset) * 1000 : 0, /^\d{1,6}$/.test(after) ? Date.now() + Number(after) * 1000 : 0));
    }
    if (!answer.ok) throw new Refused("answer");
    try {
      return await answer.json();
    } catch {
      throw new Refused(stop.signal.aborted ? "network" : "answer");
    }
  } finally {
    clearTimeout(late);
  }
}

function cell(tag: "td" | "th", text: string, label?: string, href?: string | null): HTMLElement {
  const element = document.createElement(tag);
  if (tag === "th") element.scope = "row";
  if (label) element.dataset["label"] = label;
  if (href) {
    const link = document.createElement("a");
    link.href = href;
    link.textContent = text;
    element.append(link);
  } else element.textContent = text;
  return element;
}

function rowsTo(body: HTMLElement, rows: Row[]): void {
  body.replaceChildren(
    ...rows.map((row) => {
      const tr = document.createElement("tr");
      tr.dataset["kind"] = row.kind;
      const result = cell("td", row.result, live.feed.result);
      result.className = "result";
      const took = cell("td", row.took, live.feed.took);
      took.className = "num";
      const open = cell("td", live.feed.open, "GitHub", row.url);
      open.querySelector("a")!.setAttribute("aria-label", `${live.feed.open}${colon(lang)}${row.workflow}, ${row.started}`);
      tr.append(cell("th", row.workflow), cell("td", row.how, live.feed.how), result, cell("td", row.started, live.feed.started), took, open);
      return tr;
    }),
  );
}

function daysTo(box: HTMLElement, days: DayRows[]): void {
  box.replaceChildren(
    ...days.map((one) => {
      const wrap = document.createElement("div");
      wrap.className = "day";
      const heading = document.createElement("h3");
      heading.textContent = one.date;
      const table = document.createElement("table");
      table.className = "stack";
      const head = document.createElement("thead");
      const top = document.createElement("tr");
      for (const text of [live.expected.due, live.expected.workflow, live.expected.what]) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = text;
        top.append(th);
      }
      head.append(top);
      const body = document.createElement("tbody");
      for (const slot of one.slots) {
        const tr = document.createElement("tr");
        tr.dataset["kind"] = slot.kind;
        const due = cell("td", `${slot.due} ${live.utc}`, live.expected.due);
        due.className = "num";
        tr.append(due, cell("td", slot.workflow, live.expected.workflow), cell("td", slot.what, live.expected.what, slot.url));
        body.append(tr);
      }
      table.append(head, body);
      wrap.append(heading, table);
      return wrap;
    }),
  );
}

function show(answer: Answer): void {
  const shown = view(answer, data.expected, lang, words);
  rowsTo($("live-rows"), shown.rows);
  daysTo($("live-days"), shown.days);
  $("live-off").replaceChildren(...shown.off.map((line) => Object.assign(document.createElement("li"), { textContent: line })));
  $("live-off").hidden = shown.off.length === 0;
  // Hidden text is text that only machines read, so what is not shown is not there either.
  $("live-full").textContent = shown.full ? live.full : "";
  $("live-full").hidden = !shown.full;
  $("live-since").textContent = shown.since ?? "";
  $("live-since").hidden = shown.since === null;
}

/** This copy's own receiver, by the address that the page is served from, or none. */
const receiver = receiverFor(location.hostname);
/** Until when the receiver is left alone after it did not answer: GitHub is asked meanwhile, at its own pace. */
let resting = 0;

let before: Answer = data.copy;
let states = data.copy.states;
let asked = false;
/** Whether GitHub has said which workflows are on, which only GitHub can say. Until then the copy's states stand. */
let statesAsked = false;
let next = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
const iso = (at: number) => new Date(at).toISOString().replace(/\.\d+Z$/, "Z");

// While a question is open no other one starts, and the one timer is set again only when it ends.
let open = false;

async function ask(): Promise<void> {
  if (open) return;
  open = true;
  const at = Date.now();
  next = at + EVERY;
  try {
    // The receiver first, where there is one and it is not resting; GitHub when it does not answer, or the answer cannot be read.
    let heard: { runs: Answer["runs"]; full: boolean; read: string } | null = null;
    let failed: Why | null = null;
    if (receiver && at >= resting) {
      try {
        const said = await get(`${receiver}${PATH}`);
        try {
          // Its own time, not the browser's: a receiver that stopped hearing from GitHub shows how old its answer is.
          heard = { runs: filterLive(said), full: isFullLive(said), read: readAtOf(said) };
        } catch {
          throw new Refused("answer");
        }
        next = at + RECEIVER_EVERY;
      } catch (problem) {
        const refused = problem instanceof Refused ? problem : new Refused("answer");
        failed = refused.why;
        // At GitHub's pace, or later if the receiver asked for that.
        resting = Math.min(Math.max(at + EVERY, refused.until), at + LONGEST);
      }
    }
    // Which workflows are on: once, from GitHub. With the receiver's answer in hand, GitHub not answering that changes nothing.
    const runsAsked = heard ? null : get(RUNS_URL);
    const [runs, workflows] = await Promise.all([runsAsked, statesAsked ? null : heard ? get(WORKFLOWS_URL).catch(() => null) : get(WORKFLOWS_URL)]);
    let answer: Answer;
    try {
      if (workflows) {
        states = filterWorkflows(workflows);
        statesAsked = true;
      }
      answer = heard ? { asked: heard.read, runs: heard.runs, states, full: heard.full, heard: true } : { asked: iso(at), runs: filterRuns(runs), states, full: isFull(runs) };
    } catch {
      throw new Refused("answer");
    }
    if (receiver) {
      $("live-source").textContent = heard ? live.source.receiver(receiver.slice("https://".length)) : failed ? live.source.fallback(live.why[failed]) : live.source.github;
      $("live-source").hidden = false;
    }
    show(answer);
    // Only a change of colour is said aloud, not each answer, and not the first, which only replaces the copy.
    const said = asked ? change(before, answer, words) : null;
    if (said) $("live-change").textContent = said;
    before = answer;
    asked = true;
    $("live-when").textContent = (heard ? live.heard : live.asked)(stamp(lang, answer.asked, words));
    $("live-trouble").textContent = "";
    $("live-trouble").hidden = true;
  } catch (problem) {
    const refused = problem instanceof Refused ? problem : new Refused("answer");
    next = Math.min(Math.max(next, refused.until), at + LONGEST);
    $("live-trouble").textContent = live.refused(live.why[refused.why], `${iso(next).slice(11, 16)} ${live.utc}`);
    $("live-trouble").hidden = false;
  }
  open = false;
  wait();
}

function wait(): void {
  clearTimeout(timer);
  timer = undefined;
  if (!open && document.visibilityState === "visible") timer = setTimeout(ask, Math.max(0, next - Date.now()));
}

document.addEventListener("visibilitychange", wait);
wait();
