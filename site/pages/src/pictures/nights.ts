// B1 and B2: the nights by GitHub's clock, from packages/core/data/nights.json (written by scripts/import-nights.mjs, by a pull
// request) and the start times in nightly-destroy.yml. Each start time since they came to main gets the run that GitHub's clock
// started for it, or none, and how late it came. A run belongs to the first start time of its day (UTC) before it that has
// no run yet, because GitHub starts all of a day late by about the same; if that day has none left, to the last free one of
// the days before, so that one dropped start does not make the next day's look late. Which of a day's start times a run
// belongs to, GitHub does not say: where some of that day's have a run and some none, it is said that it is not known. The
// same rules as work/github/tools/clock.py.

export interface NightRun {
  number: number;
  attempt: number;
  created: string;
  conclusion: string;
  red: string[];
}
export interface Nights {
  repo: string;
  workflow: string;
  since: string;
  until: string;
  runs: NightRun[];
}

export interface Start {
  /** When the clock should have started it, ISO. */
  due: string;
  run: NightRun | null;
  /** Minutes from when it was due to when it came. */
  late: number | null;
  /** Whose run it is, is known: not where some of this day's start times have a run and some none, nor for a run that the
   * rules gave to an earlier day than its own. */
  known: boolean;
  /** Its day ended at least 24 hours before the file's end, so a start that has not come by then is taken as dropped. Before
   * that it may still come: GitHub's clock has been more than 18 hours late. */
  final: boolean;
}

const MINUTE = 60_000;
/** The ends that GitHub shows red. */
export const RED = ["failure", "timed_out", "startup_failure", "cancelled"];

/** Every start time after `since` and before `until`, from the times of the workflow (HH:MM, UTC). */
export function startTimes(times: string[], since: string, until: string): string[] {
  const out: string[] = [];
  for (let day = Date.parse(since.slice(0, 10)); day < Date.parse(until); day += 24 * 60 * MINUTE) {
    for (const time of times) {
      const [hour, minute] = time.split(":").map(Number) as [number, number];
      const at = day + (hour * 60 + minute) * MINUTE;
      if (at > Date.parse(since) && at < Date.parse(until)) out.push(new Date(at).toISOString().replace(".000Z", "Z"));
    }
  }
  return out.toSorted();
}

/** Each start time with its run, or none. A run before any free start time stops it: it cannot be the clock's. */
export function matched(times: string[], nights: Nights): Start[] {
  const wanted = startTimes(times, nights.since, nights.until);
  const given = new Map<string, NightRun>();
  const guessed = new Set<string>();
  for (const run of nights.runs.toSorted((a, b) => a.created.localeCompare(b.created))) {
    if (run.created < nights.since || run.created >= nights.until) throw new Error(`run ${run.number} is outside the file's days`);
    const free = wanted.filter((one) => one <= run.created && !given.has(one));
    const sameDay = free.filter((one) => one.slice(0, 10) === run.created.slice(0, 10));
    const slot = sameDay[0] ?? free.at(-1);
    if (!slot) throw new Error(`run ${run.number} came before any start time that it could be for`);
    given.set(slot, run);
    if (!sameDay[0]) guessed.add(slot);
  }
  return wanted.map((due) => {
    const run = given.get(due) ?? null;
    const day = wanted.filter((one) => one.slice(0, 10) === due.slice(0, 10));
    const known = !guessed.has(due) && (day.every((one) => given.has(one)) || day.every((one) => !given.has(one)));
    const final = Date.parse(due.slice(0, 10)) + 48 * 60 * MINUTE <= Date.parse(nights.until);
    return { due, run, late: run ? Math.round((Date.parse(run.created) - Date.parse(due)) / MINUTE) : null, known, final };
  });
}

export interface NightWords {
  /** The day, as the page writes dates. */
  day: (iso: string) => string;
  late: (minutes: number) => string;
  ok: string;
  /** A run that was not green, with how many of its jobs were red; the table names them. */
  red: (jobs: number) => string;
  none: string;
  /** No run yet, but its day is too recent to say that none came. */
  notYet: string;
  /** A run that has not ended green or red: running, waiting, or another of GitHub's words, as the page says them. */
  other: (conclusion: string) => string;
  unknown: string;
  axis: string;
}

const PAD = 4;
const LINE = 16;
const BAR = 14;
const MONO = 7.8;
const SANS = 7.0;
export interface Bar {
  due: string;
  y: number;
  /** Its length, 0 when none came. */
  w: number;
  kind: "ok" | "red" | "other" | "none";
  label: string;
  /** Where its words stand: after it where they fit, else on a line of their own under it. */
  labelX: number;
  labelY: number;
  /** That whose run it was is not known, on a line of its own under the rest, where both do not fit on one line. */
  more?: { label: string; y: number };
}
export interface NightsPlan {
  width: number;
  height: number;
  x0: number;
  plotWidth: number;
  days: { label: string; y: number }[];
  times: { label: string; y: number }[];
  bars: Bar[];
  ticks: { x: number; label: string }[];
  axis: { label: string; y: number };
}

/** Where the axis ends: the next fourth hour after the latest of these starts. */
export function axisHours(starts: Start[]): number {
  return Math.ceil(Math.max(1, ...starts.map((one) => (one.late ?? 0) / 60)) / 4) * 4;
}

/** The chart: a row of days, in each a bar for each start time, as long as the clock was late, from 0. Two charts of one file
 * are given the same `top`, so that a bar's length says the same in both. */
export function nightsPlan(starts: Start[], words: NightWords, width = 288, top = axisHours(starts)): NightsPlan {
  const x0 = PAD + 5 * MONO + 8;
  // Room after the longest bar for the words of most bars; longer words go under their bar.
  const plotWidth = width - PAD - x0 - 90;
  const scale = (minutes: number) => (minutes / 60 / top) * plotWidth;
  const days: NightsPlan["days"] = [];
  const times: NightsPlan["times"] = [];
  const bars: Bar[] = [];
  let y = PAD;
  for (const day of [...new Set(starts.map((one) => one.due.slice(0, 10)))]) {
    days.push({ label: words.day(day), y: y + 12 });
    y += LINE + 2;
    for (const one of starts.filter((start) => start.due.slice(0, 10) === day)) {
      times.push({ label: one.due.slice(11, 16), y: y + 11 });
      const kind = one.run === null ? "none" : one.run.conclusion === "success" ? "ok" : RED.includes(one.run.conclusion) ? "red" : "other";
      const w = one.late === null ? 0 : Math.max(2, scale(one.late));
      const whole = label(one, words);
      const cut = whole.lastIndexOf(" (");
      const wide = (text: string) => x0 + text.length * SANS > width - PAD;
      const [said, more] = wide(whole) && !one.known && cut > 0 ? [whole.slice(0, cut), whole.slice(cut + 1)] : [whole, undefined];
      for (const line of [said, more]) if (line !== undefined && wide(line)) throw new Error(`"${line}" is wider than the picture`);
      const after = x0 + (kind === "none" ? 12 : w) + 4;
      const fits = after + said.length * SANS <= width - PAD;
      const labelY = fits ? y + 11 : y + BAR + 13;
      bars.push({ due: one.due, y, w, kind, label: said, labelX: fits ? after : x0, labelY, ...(more ? { more: { label: more, y: fits ? y + BAR + 13 : labelY + LINE } } : {}) });
      y += BAR + 4 + (fits ? 0 : LINE) + (more ? LINE : 0);
    }
    y += 6;
  }
  const axisTop = y;
  const ticks = Array.from({ length: top / 4 + 1 }, (_, i) => ({ x: x0 + scale(i * 4 * 60), label: `${i * 4}` }));
  y += 16;
  const axis = { label: words.axis, y: y + 12 };
  y += LINE + PAD;
  if (axisTop <= PAD) throw new Error("no start time to draw");
  return { width, height: y, x0, plotWidth, days, times, bars, ticks, axis };
}

/** What stands after a bar: how late, and how it ended; or that none came, or that whose it was is not known. */
export function label(one: Start, words: NightWords): string {
  if (one.run === null) return !one.final ? words.notYet : one.known ? words.none : `${words.none} (${words.unknown})`;
  const end = one.run.conclusion === "success" ? words.ok : RED.includes(one.run.conclusion) ? words.red(one.run.red.length) : words.other(one.run.conclusion);
  return `${words.late(one.late!)} · ${end}${one.known ? "" : ` (${words.unknown})`}`;
}
