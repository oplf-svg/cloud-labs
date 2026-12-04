import DEPLOY from "../../../deploy/deploy.py?raw";
import places from "../../../packages/core/data/places.json";
import { WITHOUT_STACK } from "../pictures/alone.ts";
import { WORLD } from "./stages.ts";

export interface Copy {
  /** The cloud that it is on. */
  id: string;
  /** Not there as long as that copy is built and not public. */
  host?: string;
}

/** The copies of this site, one for each cloud that serves it. A copy cannot know which of them it is, so all are named on each. */
export function copiesOf(places: Record<string, string>, site: string[]): Copy[] {
  const unknown = Object.keys(places).filter((id) => !site.includes(id));
  if (unknown.length > 0) throw new Error(`${unknown.join()} does not serve this site`);
  return site.map((id) => {
    const host = places[id];
    if (!host) throw new Error(`nobody has said where the copy on ${id} is`);
    return host === "off" ? { id } : { id, host };
  });
}

/** The clouds whose copy is public. */
export const onlyOn = (copies: Copy[]): string[] => copies.filter(({ host }) => host).map(({ id }) => id);

/** The clouds that serve this site: those of its stack, then those whose copy no Terraform stack holds (Google's). */
export const SERVING = [...WORLD.site, ...(WITHOUT_STACK["site"] ?? [])];
export const COPIES = copiesOf(places, SERVING);
/** The copies without a stack: put live only after a person has seen them on a preview channel. */
export const SEEN_FIRST = COPIES.filter(({ id }) => (WITHOUT_STACK["site"] ?? []).includes(id)).map(({ id }) => id);
/** The copies that ignore what is sent to them instead of refusing it, as deploy.py's WRITES says and its check asks. */
export function ignoring(deploy: string): string[] {
  const line = /^WRITES = \{((?:"[a-z]+": "(?:refused|ignored)"(?:, )?)+)\}$/m.exec(deploy);
  if (!line) throw new Error("deploy.py: WRITES is not in the form that the page reads");
  return [...line[1]!.matchAll(/"([a-z]+)": "ignored"/g)].map((hit) => hit[1]!);
}
export const IGNORING = COPIES.filter(({ id }) => ignoring(DEPLOY).includes(id)).map(({ id }) => id);
/** The copies that are off until they are on their free plan: those of the stack. */
export const PLAN_PENDING = COPIES.filter(({ id, host }) => !host && !SEEN_FIRST.includes(id)).map(({ id }) => id);
export const ON = onlyOn(COPIES);
