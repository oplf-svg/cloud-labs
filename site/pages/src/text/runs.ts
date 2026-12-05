import deploys from "../../../packages/core/data/deploys.json";
import receivers from "../../../packages/core/data/receiver-runs.json";
import file from "../../../packages/core/data/runs.json";

export type Run = (typeof file.runs)[number] & { attempt?: number };
export type Deploy = Omit<Run, "lanes">;

/** The oldest first, by when they began: one that is repeated later is newer than those in between. */
const byTime = <T extends { date: string }>(runs: T[]): T[] => runs.toSorted((a, b) => a.date.localeCompare(b.date));

/** What a deploy says that it asked, and the answer that has to come: `SAID` of scripts/import-deploys.mjs, which a test compares. */
export const ANSWERS: Record<string, string> = {
  "\\d{1,4} addresses with the bytes that were built": "all",
  "each with its own type": "all",
  "headers that protect visitors": "all",
  cookies: "none",
  "sign-in pages": "none",
  "an address that does not exist": "404 and its page",
  "a page without its last slash": "moved there",
  "a visit without TLS": "moved to TLS",
  "something sent to it": "refused",
};
/** Where a copy wants another answer: `OWN` of scripts/import-deploys.mjs. Google's copy ignores what is sent to it. */
export const OWN_ANSWERS: Record<string, Record<string, string>> = { gcp: { "something sent to it": "ignored" } };
/** Lines that no run said: the importers write them when a run ended before it said anything, or a deploy asked no address. */
export const UNSAID = { ended: "end with an answer", none: "0 addresses with the bytes that were built" } as const;

export const RUNS: Run[] = byTime(file.runs as Run[]);
export const DEPLOYS: Deploy[] = byTime(deploys.runs as Deploy[]);
/** What each receiver's deploy asked its receiver as a stranger (scripts/import-receivers.mjs), on file since the first import by import.yml. */
export interface ReceiverRun {
  workflow: string;
  number: number;
  attempt: number;
  url: string;
  commit: string;
  date: string;
  /** Only once the importer has checked its attestation. */
  image?: string;
  checks: { at: number; lane: string; what: string; got: string; ok: boolean; wanted?: string }[];
}
export const RECEIVER_RUNS: ReceiverRun[] = byTime(receivers.runs as ReceiverRun[]);
export const FIRST = RUNS[0]!;
export const LATEST = RUNS.at(-1)!;
