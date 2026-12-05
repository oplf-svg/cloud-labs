import { DEPLOYS, RECEIVER_RUNS, RUNS } from "./runs.ts";

export type EvidenceKind = "signIn" | "deploy" | "receiver";

/**
 * /proof/ 4: the newest run on file of each kind, as of the build: the sign-in test (runs.json), the site's deploys
 * (deploys.json) and the receivers' deploys that asked their receiver (receiver-runs.json). Null: none on file yet.
 * Nothing re-imports them by itself, so these dates are as old as the newest import.
 */
export const EVIDENCE_AS_OF: { kind: EvidenceKind; date: string | null }[] = [
  { kind: "signIn", date: RUNS.at(-1)?.date ?? null },
  { kind: "deploy", date: DEPLOYS.at(-1)?.date ?? null },
  { kind: "receiver", date: RECEIVER_RUNS.at(-1)?.date ?? null },
];
