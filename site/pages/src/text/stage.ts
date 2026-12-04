// Which stage a claim has reached. Nobody types it: it follows from its tests, from what was recorded, and from the
// list of clouds. Nothing in here knows how many clouds there are.

export const STAGES = ["proven", "shown", "rehearsed", "planned"] as const;
export type Stage = (typeof STAGES)[number];

/** Where a claim has to hold: on every cloud, where this site is served from, or only in the code and on these pages. */
export type Holds = "clouds" | "site" | "here";

export interface Cloud {
  id: string;
  name: string;
  /** A cloud counts from the day that a person says so. Before, it is only named as the next one. */
  counts: boolean;
}

export interface Check {
  lane: string;
  what: string;
  got: string;
  ok: boolean;
}

export interface Recorded {
  kind: string;
  date: string;
  /** The fingerprint of the image that ran. The importer fills it in only after it has checked the signature. */
  image?: string;
  checks: Check[];
}

export interface Standing {
  holds: Holds;
  /** How many links to its evidence it has. They lead to tests that can fail and run in CI. */
  tests: number;
  /** For a claim about which one green run says little: what the newest recorded run on GitHub's machines has to have said. */
  often?: { kind: string; times: number; checks: string[] };
  /** A project that runs as an image is shown only from a signed one. */
  signed?: boolean;
  /** Which recorded checks show it: each of these sentences, as a pattern, has to be there with this answer and no other. */
  seen?: { kind: string; checks: string[]; got: string };
}

export interface World {
  clouds: Cloud[];
  /** The clouds that serve this site, from stacks.json. */
  site: string[];
  runs: Recorded[];
}

/** The clouds on which the claim has to hold. */
export function wanted({ holds }: Standing, { clouds, site }: World): string[] {
  if (holds === "here") return [];
  return holds === "site" ? site : clouds.filter((cloud) => cloud.counts).map((cloud) => cloud.id);
}

/** The newest run of one kind that asked this lane, with what it said there. */
function newest({ runs }: World, kind: string, lane: string): { run: Recorded; said: Check[] } | undefined {
  const asked = runs.filter((run) => run.kind === kind && run.checks.some((check) => check.lane === lane));
  const run = asked.toSorted((a, b) => a.date.localeCompare(b.date)).at(-1);
  return run && { run, said: run.checks.filter((check) => check.lane === lane) };
}

const right = (check: Check) => check.ok && check.got !== "nothing there";
const whole = (pattern: string) => new RegExp(`^(?:${pattern})$`);

/** What the newest run that asked said about a claim on one cloud. "Nothing there" says nothing, for or against. */
function answer(claim: Standing, cloud: string, world: World): "passed" | "failed" | "open" {
  if (!claim.seen) return "open";
  const { kind, checks, got } = claim.seen;
  const last = newest(world, kind, cloud);
  if (!last || (claim.signed && !last.run.image)) return "open";
  const found = checks.map((one) => last.said.filter((check) => whole(one).test(check.what)));
  if (found.flat().some((check) => !check.ok || (check.got !== got && check.got !== "nothing there"))) return "failed";
  if (found.length > 0 && found.every((some) => some.length > 0 && some.every((check) => check.got === got))) return "passed";
  // It was wrong somewhere else and never came to this, for example because the sign-in was refused.
  return found.some((some) => some.length === 0) && !last.said.every((check) => check.ok) ? "failed" : "open";
}

/** /proof/ 1: the lines that its answer on one cloud stands on: of the newest run that asked there, those that its patterns
 * name, with that run's time. None for a claim that no run shows, or where no run has asked yet. */
export function linesOf(claim: Standing, cloud: string, world: World): { date: string; checks: Check[] } | undefined {
  if (!claim.seen) return undefined;
  const seen = claim.seen;
  const last = newest(world, seen.kind, cloud);
  if (!last) return undefined;
  return { date: last.run.date, checks: last.said.filter((check) => seen.checks.some((one) => whole(one).test(check.what))) };
}

/** The world as it was at a time: only the runs that had been recorded by then. */
export const asOf = (world: World, time: string): World => ({ ...world, runs: world.runs.filter((run) => run.date <= time) });

/** Those of them on which the newest run that asked has shown it, and those on which it was wrong. */
export const passed = (claim: Standing, world: World): string[] => wanted(claim, world).filter((cloud) => answer(claim, cloud, world) === "passed");
export const failed = (claim: Standing, world: World): string[] => wanted(claim, world).filter((cloud) => answer(claim, cloud, world) === "failed");

/** How often in a row it was right on GitHub's machines, by the newest run that counted. 0 if anything in it was wrong, is missing or is said twice. */
export function inARow({ often }: Standing, world: World): number {
  if (!often) return 0;
  const said = newest(world, often.kind, "ci")?.said ?? [];
  if (!said.every(right) || !often.checks.every((one) => said.some((check) => whole(one).test(check.what)))) return 0;
  const counted = said.flatMap((check) => /^right (\d+) times in a row$/.exec(check.what)?.slice(1).map(Number) ?? []);
  return counted.length === 1 ? counted[0]! : 0;
}

/** Of 100 runs, how many could still fail at most if it was right so often in a row, with 95% certainty. */
export const couldFail = (times: number): number => Math.ceil(100 * (1 - 0.05 ** (1 / times)));

export function stage(claim: Standing, world: World): Stage {
  if (claim.tests === 0) return "planned";
  if (claim.often && inARow(claim, world) < claim.often.times) return "planned";
  if (claim.holds === "here") return "proven";
  const all = wanted(claim, world);
  const there = passed(claim, world);
  if (there.length === 0) return "rehearsed";
  return there.length === all.length ? "proven" : "shown";
}

/** A rule of the house rests on claims, so it is as far as the one that is furthest behind. */
export function weakest(stages: Stage[]): Stage {
  return STAGES[Math.max(...stages.map((one) => STAGES.indexOf(one)), stages.length ? 0 : STAGES.length - 1)]!;
}

/** Their names as a sentence has them, in the language of the page. */
export function names(ids: string[], clouds: Cloud[], lang: "en" | "es" | "fr"): string {
  const list = clouds.filter((cloud) => ids.includes(cloud.id)).map((cloud) => cloud.name);
  return new Intl.ListFormat(lang === "en" ? "en-GB" : lang, { type: "conjunction" }).format(list);
}
