// L1: each copy of the site reads the receiver of its own cloud, which hears from GitHub within seconds, and nothing of the
// other cloud. The page has the same bytes on every copy, so it picks the receiver by the address it is served from; on any
// other address (this Mac, a test, a copy that is not public yet) it has none and asks GitHub alone. What a receiver sends is trusted no more than GitHub's
// answer: it goes through the same filter, and is set as text.
//
// The addresses stand in packages/core/data/receivers.json. Until all are known they end in .invalid, which no name can, and a
// test stays red: the release fills them in.
import DOMAIN from "../../../packages/core/data/domain.json";
import PLACES from "../../../packages/core/data/places.json";
import RECEIVERS from "../../../packages/core/data/receivers.json";
import { REPO, filterRuns, type Run } from "./feed.ts";

export type Cloud = "aws" | "azure" | "gcp";
export const CLOUDS: Cloud[] = ["aws", "azure", "gcp"];
export const PATH = "/live.json";
/** How often the page asks its receiver while the tab is visible. */
export const RECEIVER_EVERY = 10 * 1000;
/** As many runs as the receiver sends. */
export const MOST = 50;

const ORIGIN = /^https:\/\/[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z]{2,}$/;
/** Stops at a receiver that is not an address of the form https://name, or at one address for two clouds. */
export function checkReceivers(receivers: Record<Cloud, string>): void {
  for (const cloud of CLOUDS) if (!ORIGIN.test(receivers[cloud])) throw new Error(`receivers.json: the ${cloud} receiver is not an address of the form https://name`);
  for (const [i, cloud] of CLOUDS.entries()) for (const other of CLOUDS.slice(i + 1)) if (receivers[cloud] === receivers[other]) throw new Error(`receivers.json: the receivers of ${cloud} and ${other} have one address`);
}
checkReceivers(RECEIVERS);

export const RECEIVER: Record<Cloud, string> = RECEIVERS;
/** The receivers' addresses that are still the placeholders. */
export const PLACEHOLDERS = CLOUDS.filter((cloud) => RECEIVERS[cloud].endsWith(".invalid"));

/** The receiver of the copy that the page is served from, or none: by its cloud's address or by its own name under the domain
 *  (aws.oplf.dev). A copy that is off has neither. The domain itself is no copy's name, since any of them may answer it. */
export function receiverFor(host: string): string | null {
  const cloud = CLOUDS.find((one) => PLACES[one] !== "off" && (host === PLACES[one] || host === `${DOMAIN.copies[one]}.${DOMAIN.domain}`));
  return cloud ? RECEIVERS[cloud] : null;
}

/** The runs in a receiver's answer, as the page shows GitHub's: through the same filter, newest first. */
export function filterLive(answer: unknown): Run[] {
  const body = (answer ?? {}) as { repository?: unknown; runs?: unknown };
  if (body.repository !== REPO) throw new Error("the receiver's answer is not about this repo");
  if (!Array.isArray(body.runs)) throw new Error("the receiver's answer has no list of runs");
  // Put in GitHub's own words, so that one filter reads both. The workflow becomes a path only as a name of letters and hyphens.
  const workflow_runs = body.runs.slice(0, MOST).map((item) => {
    const run = (item ?? {}) as Record<string, unknown>;
    const name = typeof run["workflow"] === "string" && /^[a-z-]{1,40}$/.test(run["workflow"]) ? run["workflow"] : "";
    return { id: run["run"], path: `.github/workflows/${name}.yml`, event: run["event"], status: run["status"], conclusion: run["conclusion"], run_attempt: run["attempt"], created_at: run["created_at"], run_started_at: run["started_at"], updated_at: run["updated_at"] };
  });
  return filterRuns({ workflow_runs });
}

/** When the receiver read what it answers, to the second. Stops at a time that is not in its form. */
export function readAtOf(answer: unknown): string {
  const read = (answer as { read_at?: unknown })?.read_at;
  const hit = typeof read === "string" ? /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d{1,9})?Z$/.exec(read) : null;
  const at = hit ? `${hit[1]}Z` : "";
  if (!hit || Number.isNaN(Date.parse(at)) || new Date(at).toISOString() !== at.replace("Z", ".000Z")) throw new Error("the receiver's answer has no time of its own");
  return at;
}

/** Whether the receiver's answer held as many runs as it sends at most. */
export const isFullLive = (answer: unknown) => Array.isArray((answer as { runs?: unknown })?.runs) && (answer as { runs: unknown[] }).runs.length >= MOST;
