// The rounds that the site plays: the real ones in evidence/arena, and nothing else. While there is none, there is no page about it.
// Only the tests' own build (ARENA_TRIAL=1) plays the made-up ones, and says so on the page.
import { ATTACKS, madeUp, roundOf, type Attack, type Round } from "./record.ts";

export interface Recording { id: string; file: unknown; round: Round }

export function choose(real: Record<string, unknown>, made: Record<string, unknown>, trial: boolean): Recording[] {
  const named = (files: Record<string, unknown>) =>
    Object.entries(files).map(([path, file]) => {
      const id = path.slice(path.lastIndexOf("/") + 1).replace(/\.json$/, "");
      const round = roundOf(file);
      if (!round) throw new Error(`${path}: there is no round in it`);
      return { id, file, round };
    });
  const found = named(real);
  for (const { id, file, round } of found) {
    if (madeUp(round) || !round.image) throw new Error(`evidence/arena/${id}.json is a made-up round, or names no image`);
    if ((file as { round?: unknown }).round !== id) throw new Error(`evidence/arena/${id}.json has the name of another round`);
  }
  return trial ? named(made) : found.toSorted((a, b) => b.id.localeCompare(a.id));
}

/** What the stage offers: the newest round of each attack, whatever came of it, in the order of the attacks. So nobody picks a nice one. */
export const newest = (all: Recording[]): Recording[] => ATTACKS.flatMap((attack) => all.find(({ round }) => round.attack === attack) ?? []);

export interface Tally { attack: Attack; played: number; survived: number; won: number; unjudged: number; down: number }

/** Every round counts, also one without a verdict: nobody could judge it. */
export function tally(all: Recording[]): Tally[] {
  return ATTACKS.flatMap((attack) => {
    const rounds = all.filter(({ round }) => round.attack === attack).map(({ round }) => round.verdict);
    const of = (result: string) => rounds.filter((verdict) => (verdict?.result ?? "unjudged") === result).length;
    return rounds.length === 0 ? [] : [{ attack, played: rounds.length, survived: of("survived"), won: of("won"), unjudged: of("unjudged"), down: Math.max(...rounds.map((verdict) => verdict?.down ?? 0)) }];
  });
}

export const TRIAL = process.env["ARENA_TRIAL"] === "1";
export const RECORDINGS = choose(
  import.meta.glob("../../../evidence/arena/*.json", { eager: true, import: "default" }),
  TRIAL ? import.meta.glob(["../../fixtures/arena/*.json", "!../../fixtures/arena/door-*.json"], { eager: true, import: "default" }) : {},
  TRIAL,
);
/** The tests want each of the made-up ones on the stage. */
export const STAGE = TRIAL ? RECORDINGS : newest(RECORDINGS);
