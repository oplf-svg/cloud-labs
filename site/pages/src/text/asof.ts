import { FILES } from "../pictures/lab.ts";
import { DEPLOYS, RECEIVER_RUNS, RUNS } from "./runs.ts";
import type { Lang } from "./types.ts";

export type EvidenceKind = "signIn" | "deploy" | "receiver";

/**
 * /proof/ 4: the newest run on file of each kind, as of the build: the sign-in test (runs.json), the site's deploys
 * (deploys.json) and the receivers' deploys that asked their receiver (receiver-runs.json). Null: none on file yet.
 * They move only when an import (import.yml, a pull request that the owner approves) has been merged.
 */
export const EVIDENCE_AS_OF: { kind: EvidenceKind; date: string | null }[] = [
  { kind: "signIn", date: RUNS.at(-1)?.date ?? null },
  { kind: "deploy", date: DEPLOYS.at(-1)?.date ?? null },
  { kind: "receiver", date: RECEIVER_RUNS.at(-1)?.date ?? null },
];

/** When import.yml asks GitHub's clock to start: its one cron line, of a day of the week. Any other form stops the build. */
export function importAt(text: string): { weekday: number; time: string } {
  const lines = [...text.matchAll(/^\s*- cron: "(\d{1,2}) (\d{1,2}) \* \* ([0-6])"\s*$/gm)];
  if (lines.length !== 1 || (text.match(/cron:/g) ?? []).length !== 1) throw new Error("import.yml: not exactly one cron line of a day of the week");
  const [, minute, hour, weekday] = lines[0]!;
  return { weekday: Number(weekday), time: `${hour!.padStart(2, "0")}:${minute!.padStart(2, "0")}` };
}
export const IMPORT_AT = importAt(FILES["import.yml"] ?? "");

/** The day of the week as each language names it: 29 November 2026 was a Sunday, day 0 of cron. */
export const weekday = (lang: Lang, n: number): string =>
  new Intl.DateTimeFormat(lang, { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 10, 29 + n)));
