import stacks from "../../../../stacks.json";
import { WITHOUT_STACK } from "../pictures/alone.ts";
import { CLAIMS } from "./claims.ts";
import { CLOUDS, named } from "./clouds.ts";
import { asOf, failed, linesOf, passed, stage, wanted, weakest, STAGES, type Check, type Recorded, type Stage, type Standing, type World } from "./stage.ts";
import { DEPLOYS, RECEIVER_RUNS, RUNS } from "./runs.ts";
import type { Claim, Lang } from "./types.ts";

/** What the stages follow from: the clouds that count, those that serve this site, and the recorded runs. */
type Seen = Pick<Recorded, "date" | "checks" | "image">;
/** The kinds of runs that are on file: the sign-in test, what each deploy of the site asked as a visitor, and what each deploy
 * of a receiver asked it as a stranger (kind live, with the image that answered once the importer checked its attestation). */
export const recorded = (signIns: Seen[], deploys: Seen[], receivers: Seen[] = []): Recorded[] => [
  ...signIns.map(({ date, checks }) => ({ kind: "sign-in", date, checks })),
  ...deploys.map(({ date, checks }) => ({ kind: "deploy", date, checks })),
  ...receivers.map(({ date, checks, image }) => ({ kind: "live", date, checks, ...(image ? { image } : {}) })),
];

export const WORLD: World = {
  clouds: CLOUDS,
  // The clouds that serve this site: those of its stack, then those whose copy no Terraform stack holds (Google's).
  site: [...stacks.stacks.find(({ name }) => name === "site")!.clouds, ...(WITHOUT_STACK["site"] ?? [])],
  runs: recorded(RUNS, DEPLOYS, RECEIVER_RUNS),
};

export const standing = (claim: Claim): Standing => ({ ...claim, tests: claim.evidence.length });
const known = new Map(CLAIMS.map((claim) => [claim.id, claim]));
export const claimOf = (id: string): Claim => known.get(id) ?? raise(id);
const raise = (id: string): never => {
  throw new Error(`there is no claim ${id}`);
};

export const stageOf = (claim: Claim): Stage => stage(standing(claim), WORLD);
/** A rule or a part rests on claims, and is as far as the one that is furthest behind. */
export const stageOfAll = (ids: string[]): Stage => weakest(ids.map((id) => stageOf(claimOf(id))));
export const countOf = (claims: Claim[]): Record<Stage, number> => Object.fromEntries(STAGES.map((one) => [one, claims.filter((claim) => stageOf(claim) === one).length])) as Record<Stage, number>;

/** Where it passed, where it failed and where it was not asked yet, in words. Empty for what has nothing to do with a cloud, and for what is to come. */
export function where(claim: Claim, lang: Lang, world = WORLD): { on: string; off: string; notYet: string } {
  const it = standing(claim);
  if (stage(it, world) === "planned") return { on: "", off: "", notYet: "" };
  const [on, off] = [passed(it, world), failed(it, world)];
  return { on: named(on, lang), off: named(off, lang), notYet: named(wanted(it, world).filter((cloud) => !on.includes(cloud) && !off.includes(cloud)), lang) };
}

/** A piece of a sentence: a cloud's name, apart, so that it can carry that cloud's colour, or the words between. */
export interface Piece {
  text: string;
  cloud?: string;
}
type Said = (clouds: string) => string;
const MARK = "\u0000";
/** The sentence that where() and the page's words make, in pieces. Joined, it is that sentence, to the letter. */
export function whereSaid(claim: Claim, lang: Lang, words: { on: Said; failed: Said; notYet: Said }, world = WORLD): Piece[] {
  const it = standing(claim);
  if (stage(it, world) === "planned") return [];
  const [on, off] = [passed(it, world), failed(it, world)];
  const lists: [string[], Said][] = [[on, words.on], [off, words.failed], [wanted(it, world).filter((cloud) => !on.includes(cloud) && !off.includes(cloud)), words.notYet]];
  const pieces: Piece[] = [];
  for (const [ids, say] of lists) {
    const clouds = CLOUDS.filter((cloud) => ids.includes(cloud.id));
    if (clouds.length === 0) continue;
    const [before, after] = say(MARK).split(MARK);
    if (pieces.length > 0) pieces.push({ text: " " });
    pieces.push({ text: before! });
    let element = 0;
    for (const part of new Intl.ListFormat(lang === "en" ? "en-GB" : lang, { type: "conjunction" }).formatToParts(clouds.map((cloud) => cloud.name))) {
      pieces.push(part.type === "element" ? { text: part.value, cloud: clouds[element++]!.id } : { text: part.value });
    }
    pieces.push({ text: after! });
  }
  return pieces.filter((piece) => piece.text !== "");
}

/** /proof/ 1: on each cloud that a claim is wanted on, in the order of the clouds, the lines of the newest run that asked there. */
export function quoted(claim: Claim, world = WORLD): { cloud: string; date: string; checks: Check[] }[] {
  return wanted(standing(claim), world).flatMap((cloud) => {
    const lines = linesOf(standing(claim), cloud, world);
    return lines && lines.checks.length > 0 ? [{ cloud, ...lines }] : [];
  });
}

/** How long back "changed" looks, from the newest run on file. */
export const CHANGED_DAYS = 7;
/** The time that "changed" counts from: CHANGED_DAYS before the newest run on file. */
export const changedFrom = (world = WORLD): string => {
  const newest = world.runs.map((run) => run.date).toSorted().at(-1)!;
  return new Date(Date.parse(newest) - CHANGED_DAYS * 86_400_000).toISOString();
};
/** The first run on file that asked a cloud's copy of this site: a deploy with a line of that cloud. Null: none yet. */
export const firstAsked = (cloud: string, world = WORLD): string | null =>
  world.runs.filter((run) => run.kind === "deploy" && run.checks.some(({ lane }) => lane === cloud)).map(({ date }) => date).toSorted()[0] ?? null;

/** A cloud that serves this site, counted only from the first run on file that asked its copy. */
export interface Counted {
  cloud: string;
  from: string;
}

/** /proof/ 1: the claims whose stage is another now than with the runs recorded by then, in the order of the claims. Where a
 * claim of the site moved only because a cloud's copy was first asked after then, `counted` names those clouds and that day:
 * without them, it would not have moved. The stages are the same either way; this is only what the page says beside them. */
export function changedSince(claims: Claim[], time: string, world = WORLD): { claim: Claim; before: Stage; now: Stage; counted: Counted[] }[] {
  const then = asOf(world, time);
  const late = world.site.flatMap((cloud) => {
    const from = firstAsked(cloud, world);
    return from !== null && from > time ? [{ cloud, from }] : [];
  });
  const earlier = { ...world, site: world.site.filter((cloud) => !late.some((one) => one.cloud === cloud)) };
  return claims
    .map((claim) => {
      const [before, now] = [stage(standing(claim), then), stage(standing(claim), world)];
      const onlyBy = claim.holds === "site" && late.length > 0 && earlier.site.length > 0 && stage(standing(claim), asOf(earlier, time)) === stage(standing(claim), earlier);
      return { claim, before, now, counted: onlyBy ? late : [] };
    })
    .filter(({ before, now }) => before !== now);
}
