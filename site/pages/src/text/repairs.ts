import { CLOUDS } from "./clouds.ts";
import file from "../../../evidence/repairs.json";

/** What scripts/import-repairs.mjs wrote: what was seen to go wrong, and what was put right by itself. */
export interface Counted {
  row: "release" | "lost" | "packages" | "other" | "rehearsal";
  kind: "release" | "lost-events" | "package-notice" | "not-arrived" | "undone" | "undo-failed" | "live-differs" | "once-broken" | "firewall-open" | "zone-wrong" | "waits-for-owner" | "not-approved" | "did-not-run" | "silent-elsewhere" | "red-elsewhere" | "behind-main" | "resend-broken" | "not-restarted" | "unknown" | "rehearsal";
  /** The cloud of the receiver that was deployed; null for what the watcher alone saw. */
  cloud: "aws" | "azure" | null;
  opened: string;
  by: "alone" | "not" | "open";
  url: string;
  issue: string | null;
  run: number | null;
  rehearsal: { number: number; fails: "arrival" | "deploy"; approved: string[]; seconds: number | null } | null;
}
export const REPAIRS = file as unknown as { until: string; watchedSince: string; undoSince: { aws: string; azure: string }; issues: { number: number; opener: { url: string; byHand: boolean } | null }[]; entries: Counted[] };

type Real = Counted & { row: Exclude<Counted["row"], "rehearsal">; kind: Exclude<Counted["kind"], "rehearsal"> };
/** Real troubles and rehearsals never share a number. */
export const COUNTED = REPAIRS.entries.filter((entry): entry is Real => entry.row !== "rehearsal");
export const REHEARSED = REPAIRS.entries.filter((entry) => entry.row === "rehearsal");

export const ROWS_SHOWN = ["release", "lost", "packages", "other"] as const;
/** The entries behind each number of a row. */
export function cellsOf(row: (typeof ROWS_SHOWN)[number], entries: Counted[] = REPAIRS.entries) {
  const seen = entries.filter((entry) => entry.row === row);
  return { seen, alone: seen.filter(({ by }) => by === "alone"), not: seen.filter(({ by }) => by === "not"), open: seen.filter(({ by }) => by === "open") };
}

/** The receivers with an undo: each cloud's workflow, which is also the name of the environment of its deploy. */
export const UNDOS = { aws: "live-aws", azure: "live" } as const;
export const nameOf = (cloud: keyof typeof UNDOS) => CLOUDS.find(({ id }) => id === cloud)!.name;
