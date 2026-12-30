// The rounds that the site plays: the real ones in evidence/arena, and nothing else. While there is none, there is no page about it.
// Only the tests' own build (ARENA_TRIAL=1) plays the made-up ones, and says so on the page.
import type { ArenaWords } from "../text/arena.ts";
import { measured } from "./frame.ts";
import { ATTACKS, madeUp, roundOf, unplayed, type Attack, type Round } from "./record.ts";

export interface Recording {
  id: string; file: unknown; round: Round;
  /** It never began: counted and listed, never on the stage. */
  unplayed?: true;
}

export function choose(real: Record<string, unknown>, made: Record<string, unknown>, trial: boolean): Recording[] {
  const named = (files: Record<string, unknown>) =>
    Object.entries(files).map(([path, file]): Recording => {
      const id = path.slice(path.lastIndexOf("/") + 1).replace(/\.json$/, "");
      const played = roundOf(file);
      const round = played ?? unplayed(file);
      if (!round) throw new Error(`${path}: there is no round in it`);
      return played ? { id, file, round } : { id, file, round, unplayed: true };
    });
  const found = named(real);
  for (const { id, file, round } of found) {
    if (madeUp(round) || !round.image) throw new Error(`evidence/arena/${id}.json is a made-up round, or names no image`);
    if ((file as { round?: unknown }).round !== id) throw new Error(`evidence/arena/${id}.json has the name of another round`);
  }
  return trial ? named(made) : found.toSorted((a, b) => b.id.localeCompare(a.id));
}

/** What the stage offers: the newest round of each attack that began, whatever came of it, in the order of the attacks. So nobody picks a nice one. */
export const newest = (all: Recording[]): Recording[] => ATTACKS.flatMap((attack) => all.find((one) => !one.unplayed && one.round.attack === attack) ?? []);

export interface Tally {
  attack: Attack; played: number; survived: number; won: number; unjudged: number;
  /** The most seconds refused in one round. Null if it was measured in none. */
  down: number | null;
  /** How many of them gave no number of seconds. */
  unmeasured: number;
}

const judged = ({ round: { verdict } }: Recording) => verdict?.result === "survived" || verdict?.result === "won";

/** Every round counts, also one without a verdict: nobody could judge it. */
export function tally(all: Recording[]): Tally[] {
  return ([...ATTACKS, "other"] as const).flatMap((attack) => {
    const these = all.filter(({ round }) => round.attack === attack);
    const rounds = these.map(({ round }) => round.verdict);
    const seen = these.map(({ round }) => measured(round));
    const downs = seen.filter((down) => down !== null);
    const of = (result: string) => rounds.filter((verdict) => (verdict?.result ?? "unjudged") === result).length;
    return rounds.length === 0 ? [] : [{ attack, played: rounds.length, survived: of("survived"), won: of("won"), unjudged: of("unjudged"), down: downs.length === 0 ? null : Math.max(...downs), unmeasured: seen.length - downs.length }];
  });
}

export interface Group extends Tally {
  /** In the order in which they were given: the newest first. */
  rounds: Recording[];
  /** How many were judged, and how many messages the judge missed in those. Null if none was judged: of the others nobody counted. */
  judged: number;
  lost: number | null;
}

/** The rounds of each attack, for the list, with what can be said of them together. */
export function groups(all: Recording[]): Group[] {
  return tally(all).map((row) => {
    const rounds = all.filter(({ round }) => round.attack === row.attack);
    const counted = rounds.filter(judged).map(({ round }) => round.verdict!);
    return {
      ...row, rounds,
      judged: counted.length,
      lost: counted.length === 0 ? null : counted.reduce((sum, { sent, stored }) => sum + Math.max(0, sent - stored), 0),
    };
  });
}

/** The most seconds refused, and where it was not measured in every round, in how many not. */
export const mostDown = ({ down, unmeasured }: Tally, words: ArenaWords): string =>
  down === null ? words.tally.unmeasured : `${words.clock.seconds(down)}${unmeasured > 0 ? ` (${words.group.unmeasured(unmeasured)})` : ""}`;

/** Why the platform did not survive a round. */
export function whyNot({ unplayed, round: { verdict } }: Recording, words: ArenaWords): string {
  if (!verdict || verdict.result === "survived") return "";
  // Of a round that never began, nothing says that a part died in the middle of it.
  return verdict.why.map((why) => (unplayed && why === "part_died" ? words.diedEarly : words.why[why])).join(" ");
}

export const TRIAL = process.env["ARENA_TRIAL"] === "1";
export const RECORDINGS = choose(
  import.meta.glob("../../../evidence/arena/*.json", { eager: true, import: "default" }),
  TRIAL ? import.meta.glob(["../../fixtures/arena/*.json", "!../../fixtures/arena/door-*.json"], { eager: true, import: "default" }) : {},
  TRIAL,
);
/** The tests want each of the made-up ones on the stage. */
export const STAGE = TRIAL ? RECORDINGS : newest(RECORDINGS);
