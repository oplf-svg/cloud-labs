import stacks from "../../../../stacks.json";
import { CLAIMS } from "./claims.ts";
import { CLOUDS, named } from "./clouds.ts";
import { failed, passed, stage, wanted, weakest, STAGES, type Recorded, type Stage, type Standing, type World } from "./stage.ts";
import { DEPLOYS, RUNS } from "./runs.ts";
import type { Claim, Lang } from "./types.ts";

/** What the stages follow from: the clouds that count, those that serve this site, and the recorded runs. */
type Seen = Pick<Recorded, "date" | "checks">;
/** Both kinds of runs that are on file: the sign-in test, and what each deploy asked as a visitor. */
export const recorded = (signIns: Seen[], deploys: Seen[]): Recorded[] => [...signIns.map(({ date, checks }) => ({ kind: "sign-in", date, checks })), ...deploys.map(({ date, checks }) => ({ kind: "deploy", date, checks }))];

export const WORLD: World = {
  clouds: CLOUDS,
  site: stacks.stacks.find(({ name }) => name === "site")!.clouds,
  runs: recorded(RUNS, DEPLOYS),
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
