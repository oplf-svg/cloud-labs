// What the page takes from the arena's two addresses (arena/parts/door.py starts, reader.py tells): who may ask them, and what
// their answers say. It comes over the internet, so only known words and numbers in their range get through, and whatever cannot be read counts as closed.
import DOMAIN from "../../../packages/core/data/domain.json";
import PLACES from "../../../packages/core/data/places.json";

/** A round's name (arena/parts/common.py). Only a name in this form goes into an address. */
export const NAME = /^[0-9]{8}-[0-9]{6}-[a-z0-9]{6}$/;
const START = /^https:\/\/[a-z0-9]{10,64}\.lambda-url\.eu-west-2\.on\.aws$/;
/** Reading may be from any one host: no path, no port and no star, since it goes into the content security policy as it is. */
const READ = /^https:\/\/([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/;
/** Stops at an address that is neither none nor of its form, and at one address for both. */
export function checkDoors({ start, read }: { start: string | null; read: string | null }): void {
  if (start !== null && !START.test(start)) throw new Error("arena.json: start is not an address of the form https://name.lambda-url.eu-west-2.on.aws");
  if (read !== null && !READ.test(read)) throw new Error("arena.json: read is not an address of the form https://host, without a path");
  if (start !== null && start === read) throw new Error("arena.json: start and read have one address");
}

/** Which copy a page is served from. The domain itself may be answered by any, so there the page has to ask (x-copy). */
export function whereAt(host: string): "aws" | "domain" | "other" {
  if (host === PLACES.aws || host === `${DOMAIN.copies.aws}.${DOMAIN.domain}`) return "aws";
  return host === DOMAIN.domain ? "domain" : "other";
}

const STATES = ["free", "starting", "running", "judging", "resetting", "stuck"] as const;
export interface State {
  on: boolean;
  state: (typeof STATES)[number];
  round: string | null;
  /** By the door's clock, in seconds: when the next round may start, when the current one began, and now. */
  next: number; started: number; time: number;
  /** How many of today's rounds of all visitors are left. */
  left: number;
}

const whole = (value: unknown): number | null => (typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null);

/** The answer to /state, or null if it is none. Open only if it says so with true. */
export function readState(answer: unknown): State | null {
  if (!answer || typeof answer !== "object") return null;
  const told = answer as Record<string, unknown>;
  const state = STATES.find((one) => one === told["state"]);
  if (!state) return null;
  // Of an arena that is stuck before its first reset, nothing else is said.
  if (state === "stuck" && told["on"] === false && told["time"] === undefined) return { on: false, state, round: null, next: 0, started: 0, time: 0, left: 0 };
  const [next, started, time, left] = [whole(told["next"]), whole(told["started"]), whole(told["time"]), whole(told["left"])];
  if (next === null || started === null || time === null || left === null) return null;
  const round = typeof told["round"] === "string" && NAME.test(told["round"]) ? told["round"] : null;
  return { on: told["on"] === true, state, round, next, started, time, left };
}

export type Refused = "yours" | "day" | "busy" | "off" | "trouble";
/** The answer to /start. */
export function startAnswer(status: number, body: unknown): { round: string } | { refused: Refused } {
  const told = (body && typeof body === "object" ? body : {}) as { round?: unknown; error?: unknown };
  if (status === 202 && typeof told.round === "string" && NAME.test(told.round)) return { round: told.round };
  const word = (["yours", "day", "busy", "off"] as const).find((one) => one === told.error);
  return { refused: status >= 400 && word ? word : "trouble" };
}
