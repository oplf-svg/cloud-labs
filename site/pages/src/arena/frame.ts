// What can be seen of a round at one moment. It is worked out from what was written down by then, and from nothing else: what comes later
// is not known yet, and what was not written down is shown as missing. So a round that runs and a recording are drawn by the same rules.
import { END, type Round, type Second } from "./record.ts";

/** If the last look is longer ago than this, there is a gap. A look waits two seconds for an answer, and there is one a second. */
export const LATE = 4000;

export type Event =
  | { at: number; kind: "begin" | "attack" | "failed" | "refuses" | "takes" | "end" }
  | { at: number; kind: "forged"; refused: number; accepted: number }
  | { at: number; kind: "healer"; word: Round["healer"][number]["word"]; count: number }
  | { at: number; kind: "gap"; from: number; to: number };

export interface Frame {
  /** Whether the server took what it was last asked, or that nobody wrote it down. */
  server: "waits" | "takes" | "refuses" | "missing";
  /** The numbers of the messages that the server has accepted. Whether they are stored, only the judge says. */
  accepted: Set<number>;
  waiting: number;
  /** The one record that the attack changed and nobody has put right so far. */
  changed: number | null;
  /** For how many seconds messages were refused, by the judge's rule: from each refusal to the next look. */
  down: number;
  seconds: Second[];
  events: Event[];
  over: boolean;
}

/** Whether two looks lie so far apart that nobody can say what was between them. */
export const gap = (before: Second, after: Second) => after.at - before.at > LATE;

/** Whether the looks stopped before the end. After the last second there is nothing more to look at. */
const cut = (last: Second, now: number) => last.second < END && now - last.at > LATE;

/** Everything worth a sentence, in the order of the times. */
export function events(round: Round): Event[] {
  const found: Event[] = [{ at: 0, kind: "begin" }];
  let before: Second | undefined;
  for (const second of round.seconds) {
    if (before && gap(before, second)) found.push({ at: second.at, kind: "gap", from: before.second, to: second.second });
    if (second.refused !== (before?.refused ?? false)) found.push({ at: second.at, kind: second.refused ? "refuses" : "takes" });
    before = second;
  }
  // Also before the first look, and after the last one.
  const [first, last] = [round.seconds[0], round.seconds.at(-1)];
  if (first && first.at > LATE) found.push({ at: first.at, kind: "gap", from: 0, to: first.second });
  if (last && round.ended !== null && cut(last, round.ended)) found.push({ at: round.ended, kind: "gap", from: last.second, to: END });
  if (round.attacked !== null) found.push({ at: round.attacked, kind: "attack" });
  const { struck } = round;
  // Of 20 forged messages some may get no answer. What became of the others counts all the same.
  if (struck && struck.refused !== null && struck.accepted !== null) found.push({ at: struck.at, kind: "forged", refused: struck.refused, accepted: struck.accepted });
  if (struck && !struck.landed && !struck.accepted) found.push({ at: struck.at, kind: "failed" });
  for (const { at, word, count } of round.healer) found.push({ at, kind: "healer", word, count });
  if (round.ended !== null) found.push({ at: round.ended, kind: "end" });
  return found.toSorted((a, b) => a.at - b.at);
}

/** When the last thing was written down. */
export const lengthOf = (round: Round) => Math.max(0, round.ended ?? 0, round.seconds.at(-1)?.at ?? 0, round.struck?.at ?? 0, ...round.healer.map(({ at }) => at));

/** From each refusal to the next look. While the next look is not there, it counts nothing: nobody knows yet. */
export function downOf(seconds: Second[], ended: boolean): number {
  return seconds.reduce((sum, { second, refused }, i) => sum + (refused ? (seconds[i + 1]?.second ?? (ended ? END + 1 : second)) - second : 0), 0);
}

/** Reasons that the judge gives only after it found every look in its place (arena/parts/judge.py, foul). */
const LOOKS_WHOLE = ["attack_failed", "healer_died"];
/** How far apart the judge lets two looks lie, and how long before the end the last may come (arena/parts/common.py). */
export const SLOWEST = 6;

/** The judge's own measure of looks that are all in their place. It says too slow also of looks that are. */
const inPlace = (seconds: Second[]) =>
  seconds[0]?.second === 0 && seconds.at(-1)!.second >= END - SLOWEST && seconds.every(({ second }, i) => i === 0 || second - seconds[i - 1]!.second <= SLOWEST);

/** For how many seconds one round refused messages: the judge's count, or where nobody counted, what the written seconds show. Null if
    nothing was measured: with no look written down, and where no refusal is written down but one may be missing. The stage, the table
    and the list all ask this. */
export function measured({ seconds, ended, verdict }: Round): number | null {
  if (seconds.length === 0) return null;
  const down = verdict && verdict.sent > 0 ? verdict.down : downOf(seconds, ended !== null);
  const whole = !!verdict && (verdict.result !== "unjudged" || (verdict.why.length > 0 && verdict.why.every((why) => LOOKS_WHOLE.includes(why) || (why === "too_slow" && inPlace(seconds)))));
  return down === 0 && !whole ? null : down;
}

export function frame(round: Round, now: number): Frame {
  const seconds = round.seconds.filter(({ at }) => at <= now);
  const last = seconds.at(-1);
  const ended = round.ended !== null && round.ended <= now;
  const over = now >= lengthOf(round) && (ended || round.verdict !== null);
  // A round whose part died has no end, and what it did not see it never will.
  const missing = last && (cut(last, ended ? round.ended! : now) || (over && !ended && last.second < END));
  const accepted = new Set(seconds.flatMap(({ taken }) => taken));
  const { struck } = round;
  const hit = struck && struck.at <= now && struck.landed ? struck.number : null;
  const mended = hit !== null && round.healer.some(({ at, word }) => word === "Restored" && at <= now && at >= (round.attacked ?? 0) - 1000);
  return {
    server: !last ? "waits" : missing ? "missing" : last.refused ? "refuses" : "takes",
    accepted,
    waiting: last?.waiting ?? 0,
    changed: mended ? null : hit,
    // The judge counts a last refusal to the end, also if the end was not written down. If a part died, nobody counted.
    down: downOf(seconds, ended || (over && round.verdict!.sent > 0)),
    seconds,
    events: events(round).filter(({ at }) => at <= now),
    over,
  };
}
