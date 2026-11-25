import deploys from "../../../packages/core/data/deploys.json";
import file from "../../../packages/core/data/runs.json";

export type Run = (typeof file.runs)[number] & { attempt?: number };
export type Deploy = Omit<Run, "lanes">;

/** The oldest first, by when they began: one that is repeated later is newer than those in between. */
const byTime = <T extends { date: string }>(runs: T[]): T[] => runs.toSorted((a, b) => a.date.localeCompare(b.date));

export const RUNS: Run[] = byTime(file.runs as Run[]);
export const DEPLOYS: Deploy[] = byTime(deploys.runs as Deploy[]);
export const FIRST = RUNS[0]!;
export const LATEST = RUNS.at(-1)!;
