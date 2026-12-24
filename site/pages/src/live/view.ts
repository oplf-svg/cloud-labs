// What the page says about runs and times, made once for the built page and for the browser, so they cannot differ.
import { day } from "../text/paths.ts";
import type { Lang, SiteWords } from "../text/types.ts";
import { matchDays, runUrl, type Expected, type Result, type Run, type SlotState, type State, type Workflow } from "./feed.ts";

export interface Answer {
  /** When GitHub was asked, ISO in UTC. */
  asked: string;
  runs: Run[];
  states: Partial<Record<Workflow, State>>;
  /** Whether GitHub's answer was as long as one answer can be. */
  full: boolean;
  /** Whether it is a receiver's answer, which knows only what its cloud heard from its oldest run on. */
  heard?: boolean;
}
export interface Row { id: string; workflow: string; how: string; result: string; kind: Result; started: string; took: string; url: string }
export interface SlotRow { workflow: string; due: string; what: string; kind: SlotState; url: string | null }
export interface DayRows { date: string; slots: SlotRow[] }
export interface View { rows: Row[]; days: DayRows[]; off: string[]; full: boolean; since: string | null }

/** As many rows as the page shows. */
export const ROWS = 30;

const hhmm = (iso: string) => iso.slice(11, 16);
/** A moment as each language writes its day, and the time in UTC. */
export const stamp = (lang: Lang, iso: string, words: SiteWords) => `${day(lang, iso)}, ${hhmm(iso)} ${words.live.utc}`;
const name = (workflow: Workflow, words: SiteWords) => (workflow === "unknown" ? words.live.unknownWorkflow : workflow);
/** The same, as a cell of a table says it. */
const cell = (workflow: Workflow, words: SiteWords) => (workflow === "unknown" ? words.live.otherWorkflow : workflow);
/** Times that no answer could know about say the same thing each: next to each other, they are one line, from the first to the last. */
const QUIET: SlotState[] = ["outside", "unheard"];
export function fold(slots: SlotRow[]): SlotRow[] {
  const out: (SlotRow & { last?: string; names: string[] })[] = [];
  for (const slot of slots) {
    const before = out.at(-1);
    if (before && QUIET.includes(slot.kind) && before.kind === slot.kind) {
      before.last = slot.due;
      if (!before.names.includes(slot.workflow)) before.names.push(slot.workflow);
    } else out.push({ ...slot, names: [slot.workflow] });
  }
  return out.map(({ last, names, ...slot }) => ({ ...slot, due: last ? `${slot.due}–${last}` : slot.due, workflow: names.join(", ") }));
}

export function view(answer: Answer, expected: Expected[], lang: Lang, words: SiteWords): View {
  const live = words.live;
  const rows = answer.runs.slice(0, ROWS).map((run) => {
    const took = run.started && run.result !== "running" && run.result !== "waiting" ? Math.max(0, Math.floor((Date.parse(run.updated) - Date.parse(run.started)) / 60000)) : null;
    const result = live.results[run.result] + (run.attempt > 1 ? `, ${live.attempt(run.attempt)}` : "");
    return { id: run.id, workflow: cell(run.workflow, words), how: run.workflow === "probe" && run.event === "workflow_dispatch" ? live.byDeploy : live.events[run.event], result, kind: run.result, started: stamp(lang, run.started ?? run.created, words), took: took === null ? "–" : live.took(took), url: runUrl(run) };
  });
  const days = matchDays(expected, answer.runs, answer.asked, answer.full, 7, answer.heard === true).map(({ date, slots }) => ({
    date: day(lang, `${date}T12:00:00Z`),
    slots: fold(slots.map((slot) => ({
      workflow: cell(slot.workflow, words),
      due: hhmm(slot.due),
      what: slot.state === "started" ? `${live.slots.started(live.late(slot.late!))}, ${live.results[slot.run!.result]}` : live.slots[slot.state],
      kind: slot.state,
      url: slot.run ? runUrl(slot.run) : null,
    }))),
  }));
  const off = expected
    .map(({ workflow }) => workflow)
    .filter((workflow) => (answer.states[workflow] ?? "unknown") !== "active")
    .map((workflow) => live.off(name(workflow, words), live.states[answer.states[workflow] ?? "unknown"]));
  const oldest = answer.runs.reduce<string | null>((first, run) => (first === null || run.created < first ? run.created : first), null);
  const since = answer.heard ? live.since(oldest ? stamp(lang, oldest, words) : null) : null;
  return { rows, days, off, full: answer.full && !answer.heard, since };
}

/** What a reader of the page is told when it changes: the run that began first in GitHub's order, if its colour is new. */
export const change = (before: Answer | null, now: Answer, words: SiteWords) => {
  const [was, is] = [before?.runs[0], now.runs[0]];
  if (!is || (was && was.id === is.id && was.result === is.result)) return null;
  return words.live.change(name(is.workflow, words), words.live.results[is.result]);
};
