import places from "../../../packages/core/data/places.json";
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

export const COPIES = copiesOf(places, WORLD.site);
export const ON = onlyOn(COPIES);
