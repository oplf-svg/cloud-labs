// What the stage says and draws at one moment, made once for the built page and for the browser, so they cannot differ.
import type { ArenaWords } from "../text/arena.ts";
import { frame, gap, measured, type Event, type Frame } from "./frame.ts";
import { END, MESSAGES, type Round } from "./record.ts";

/** The strip: a unit for each second, and two heights. */
export const STRIP = { width: END + 1, height: 28, up: 7, down: 18, mark: 24 };

export interface View {
  frame: Frame;
  server: string; waiting: string; store: string; healer: string;
  clock: string;
  /** The newest thing that happened, and at the end who won. */
  now: string;
  verdict: { text: string[]; kind: string } | null;
  line: { good: string; bad: string; attack: string; healer: string };
}

export function say(event: Event, round: Round, words: ArenaWords): string {
  switch (event.kind) {
    case "attack": return words.attacks[round.attack].done;
    case "forged": return words.events.forged(event.refused, event.accepted);
    case "healer": return words.healer[event.word](event.count);
    case "gap": return words.events.gap(event.from, event.to);
    default: return words.events[event.kind];
  }
}

/** The line of the recorder. Up is accepted, down is refused, and between two looks that lie too far apart there is no line. */
export function line({ seconds, events }: Pick<Frame, "seconds" | "events">): View["line"] {
  const marks = (kind: string, from: number) => events.filter((event) => event.kind === kind).map(({ at }) => `M${at / 1000} ${from}V${STRIP.height}`).join("");
  const parts = { good: "", bad: "", attack: marks("attack", 0), healer: marks("healer", STRIP.mark) };
  for (const [i, look] of seconds.entries()) {
    const { second, refused } = look;
    const next = seconds[i + 1];
    const to = next && !gap(look, next) ? next.second : second + 1;
    const y = refused ? STRIP.down : STRIP.up;
    const before = seconds[i - 1];
    if (before && before.refused !== refused && !gap(before, look)) parts.bad += `M${second} ${STRIP.up}V${STRIP.down}`;
    parts[refused ? "bad" : "good"] += `M${second} ${y}H${to}`;
  }
  return parts;
}

export function view(round: Round, now: number, words: ArenaWords): View {
  const seen = frame(round, now);
  const verdict = seen.over ? round.verdict : null;
  const healed = seen.events.findLast((event) => event.kind === "healer");
  // A round that still runs has no verdict yet, and counts along. Of a judged one, the whole round says whether anything was measured.
  const unmeasured = round.seconds.length === 0 || (round.verdict !== null && measured(round) === null);
  return {
    frame: seen,
    server: words.server[seen.server],
    waiting: words.waiting(seen.waiting),
    store: verdict && verdict.sent > 0 ? words.stored(verdict.stored, verdict.sent) : words.accepted(seen.accepted.size, MESSAGES),
    healer: healed ? say(healed, round, words) : words.silent,
    clock: unmeasured ? words.tally.unmeasured : words.clock.seconds(seen.down),
    now: verdict ? words.results[verdict.result] : say(seen.events.at(-1)!, round, words),
    // A round whose part died was never counted, so its zeros say nothing.
    verdict: verdict && { kind: verdict.result, text: [...(verdict.sent > 0 ? [words.verdict(verdict, !unmeasured)] : []), ...verdict.why.map((why) => words.why[why])] },
    line: line(seen),
  };
}
