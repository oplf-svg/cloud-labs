// One round of the arena, from what its parts wrote down: the file in the bucket, or the door's answer, also in the middle of a round.
// Both come over the internet, so nothing of them is trusted: only known words and numbers in their range get through.

export const ATTACKS = ["off", "broken", "record", "forged", "ten"] as const;
export const WORDS_OF_HEALER = ["Refused", "Wrong", "SwitchedOn", "PutBack", "Answering", "NoCause", "Damaged", "Restored", "Trouble"] as const;
export const RESULTS = ["survived", "won", "unjudged"] as const;
/** Why an attack won, or why nobody can say (arena/parts/judge.py and reset.py; a test compares). */
export const REASONS = ["lost", "changed", "twice", "forged", "unknown", "forged_accepted", "too_late", "not_ready", "steps_missing", "too_many", "too_slow", "healer_died", "down_before", "attack_failed", "unsteady", "crowded", "part_died"] as const;
/** The messages of a round are numbered from 0. */
export const MESSAGES = 51;
/** The last second in which a round is looked at (arena/parts/common.py). */
export const END = 110;

type Known<T extends readonly string[]> = T[number] | "other";
export type Attack = Known<typeof ATTACKS>;
export type HealerWord = Known<typeof WORDS_OF_HEALER>;
export type Reason = Known<typeof REASONS>;
export interface Second { at: number; second: number; taken: number[]; refused: boolean; waiting: number }
export interface Struck { at: number; landed: boolean; number: number | null; refused: number | null; accepted: number | null }
export interface Moment { at: number; word: HealerWord; count: number }
export interface Verdict { result: (typeof RESULTS)[number]; why: Reason[]; down: number; sent: number; stored: number }
export interface Round {
  attack: Attack;
  /** The commit whose image ran, if the record names it. */
  image: string | null;
  /** Every time is in milliseconds since the round began, by the clock of whoever wrote it. */
  seconds: Second[];
  attacked: number | null;
  struck: Struck | null;
  healer: Moment[];
  /** When the round wrote its last step. Null while it runs, or if a part died. */
  ended: number | null;
  verdict: Verdict | null;
}

const NO_IMAGE = "0".repeat(40);
/** Whether it is one of the made-up rounds that the tests use. */
export const madeUp = (round: Round) => round.image === NO_IMAGE;

type Fields = Record<string, unknown>;
const fields = (value: unknown): Fields => (value && typeof value === "object" && !Array.isArray(value) ? (value as Fields) : {});
const list = (value: unknown, most: number): unknown[] => (Array.isArray(value) ? value.slice(0, most) : []);
const known = <T extends readonly string[]>(words: T, value: unknown): Known<T> => (typeof value === "string" && words.includes(value) ? (value as T[number]) : "other");
const whole = (value: unknown, most: number): number | null => (typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= most ? value : null);
const MOST_AT = 4e12;
const LONGEST = 10 * 60 * 1000;

function secondOf(step: Fields, at: number): Second | null {
  const [second, waiting, refused] = [whole(step["second"], END), whole(step["waiting"], 10 * MESSAGES), whole(step["refused"], 1)];
  const taken = list(step["taken"], 100).map((number) => whole(number, MESSAGES - 1));
  if (second === null || waiting === null || refused === null || !Array.isArray(step["taken"]) || taken.includes(null)) return null;
  return { at, second, taken: taken as number[], refused: refused === 1, waiting };
}

function verdictOf(value: unknown): Verdict | null {
  const told = fields(value);
  const result = known(RESULTS, told["result"]);
  const [down, sent, stored] = [whole(told["down"], END + 1), whole(told["sent"], MESSAGES), whole(told["stored"], MESSAGES)];
  if (result === "other" || down === null || sent === null || stored === null) return null;
  return { result, why: list(told["why"], 10).map((why) => known(REASONS, why)), down, sent, stored };
}

/** The second in which the attack is made (arena/parts/common.py). */
const ATTACK = 20;
/** When a round began whose first step is not written down, told by a later one that only a round that began can have. */
function begunBy(steps: { step: Fields; at: number }[]): number | undefined {
  const after = { second: (step: Fields) => whole(step["second"], END), attack: () => ATTACK, struck: () => ATTACK, end: () => END };
  for (const [kind, seconds] of Object.entries(after)) {
    for (const { step, at } of steps) {
      const second = step["kind"] === kind ? seconds(step) : null;
      if (second !== null) return at - second * 1000;
    }
  }
  return undefined;
}

/** The round in a file or an answer. Null if there is none in it, or none that began: so a round for which the arena was not ready is
    never a recording, and a live page has to say that in its own way. A step that is not in its form is left out, and so shows as a gap. */
export function roundOf(answer: unknown): Round | null {
  const told = fields(answer);
  const steps = list(told["steps"], 500).map(fields).flatMap((step) => {
    const at = whole(step["at"], MOST_AT);
    return at === null ? [] : [{ step, at }];
  });
  const begin = steps.find(({ step }) => step["kind"] === "begin")?.at ?? begunBy(steps);
  if (begin === undefined) return null;
  const since = (at: number) => at - begin;
  const inside = (at: number) => at >= 0 && at <= LONGEST;
  const of = (kind: string) => steps.filter(({ step, at }) => step["kind"] === kind && inside(since(at)));
  const seconds: Second[] = [];
  for (const { step, at } of of("second")) {
    const second = secondOf(step, since(at));
    // Each second once, and in their order.
    if (second && second.second > (seconds.at(-1)?.second ?? -1)) seconds.push(second);
  }
  const struck = of("struck")[0];
  const healer = list(told["healer"], 200).map(fields).flatMap((moment) => {
    const written = moment["at"];
    const at = typeof written === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/.test(written) ? since(Date.parse(written)) : NaN;
    // Its clock is another one: a little before the round began is still this round.
    return at >= -5000 && at <= LONGEST ? [{ at: Math.max(0, at), word: known(WORDS_OF_HEALER, moment["word"]), count: whole(moment["count"], 1000) ?? 1 }] : [];
  });
  const verdict = fields(told["verdict"]);
  const image = told["image"] ?? verdict["image"];
  const attacked = of("attack")[0];
  const ended = of("end")[0];
  return {
    attack: known(ATTACKS, told["attack"] ?? verdict["attack"]),
    image: typeof image === "string" && /^[0-9a-f]{40}$/.test(image) ? image : null,
    seconds,
    attacked: attacked ? since(attacked.at) : null,
    struck: struck ? { at: since(struck.at), landed: struck.step["landed"] === true, number: whole(struck.step["number"], MESSAGES - 1), refused: whole(struck.step["refused"], 100), accepted: whole(struck.step["accepted"], 100) } : null,
    healer,
    ended: ended ? since(ended.at) : null,
    verdict: verdictOf(told["verdict"]),
  };
}

/** A round that has a verdict and never began: the arena was not ready, or a part died first. It is counted and listed like every
    other one, and nothing of it can be played. */
export function unplayed(answer: unknown): Round | null {
  const told = fields(answer);
  const verdict = verdictOf(told["verdict"]);
  // Any step but the one that says why it was not begun is a sign that it was.
  if (!verdict || !Array.isArray(told["steps"]) || told["steps"].some((step) => fields(step)["kind"] !== "unready")) return null;
  const judged = fields(told["verdict"]);
  const image = told["image"] ?? judged["image"];
  return {
    attack: known(ATTACKS, told["attack"] ?? judged["attack"]),
    image: typeof image === "string" && /^[0-9a-f]{40}$/.test(image) ? image : null,
    seconds: [], attacked: null, struck: null, healer: [], ended: null,
    verdict,
  };
}
