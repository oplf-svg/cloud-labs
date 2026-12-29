// The rounds that the site plays: the real ones in evidence/arena, and nothing else. While there is none, there is no page about it.
// Only the tests' own build (ARENA_TRIAL=1) plays the made-up ones, and says so on the page.
import { madeUp, roundOf, type Round } from "./record.ts";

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

export const TRIAL = process.env["ARENA_TRIAL"] === "1";
export const RECORDINGS = choose(
  import.meta.glob("../../../evidence/arena/*.json", { eager: true, import: "default" }),
  TRIAL ? import.meta.glob(["../../fixtures/arena/*.json", "!../../fixtures/arena/door-*.json"], { eager: true, import: "default" }) : {},
  TRIAL,
);
