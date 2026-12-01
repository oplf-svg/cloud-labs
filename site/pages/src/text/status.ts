// What /status.json says: the claims with their stage, and which night run to ask about. One more file of the normal build.
// Nothing in it depends on when, or for which commit, it was built, so the same content gives the same bytes: the build of a
// pull request and the one of main, and a look on any later day.
import { failed, passed, stage, wanted, type Standing, type World } from "./stage.ts";
import type { Text } from "./types.ts";

export interface Said {
  id: string;
  project: string;
  text: Text;
  standing: Standing;
}

export interface Night {
  jobs: string[];
  repo: string;
  workflow: string;
}

const STAMP = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/;

/** Keys in the order of the alphabet at every level, so that nobody's way of writing can change the bytes. */
function sorted(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sorted);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).toSorted(([a], [b]) => (a < b ? -1 : 1)).map(([key, inner]) => [key, sorted(inner)]));
}

export function statusFile(claims: Said[], world: World, night: Night): string {
  const ids = world.clouds.filter((cloud) => cloud.counts).map(({ id }) => id);
  const newest = world.runs.map((run) => run.date).toSorted().at(-1);
  if (claims.length === 0 || new Set(claims.map(({ id }) => id)).size !== claims.length) throw new Error("there are no claims, or two with the same id");
  if (!newest || !STAMP.test(newest)) throw new Error("no run is recorded, or its time has another form");
  if (night.jobs.length === 0 || new Set(night.jobs).size !== night.jobs.length) throw new Error("the night has no jobs, or one twice");
  if (ids.some((id) => !night.jobs.includes(id))) throw new Error("a cloud that counts has no job at night");
  const said = {
    form: 1,
    // The newest run that is on file: what moves a stage by itself cannot be younger. Links to evidence can.
    as_of: newest,
    clouds: world.clouds.filter(({ id }) => ids.includes(id)).map(({ id, name }) => ({ id, name })),
    claims: claims.map(({ id, project, text, standing }) => {
      const [on, off] = [passed(standing, world), failed(standing, world)];
      const far = stage(standing, world);
      // Nothing is said of a cloud for what is to come, as on the pages. Where it failed is said apart, as on the pages.
      if (far === "planned") return { id, project, stage: far, title: { en: text.en, es: text.es, fr: text.fr }, on: [], failed: [], not_yet: [] };
      return { id, project, stage: far, title: { en: text.en, es: text.es, fr: text.fr }, on, failed: off, not_yet: wanted(standing, world).filter((cloud) => !on.includes(cloud) && !off.includes(cloud)) };
    }),
    night: { jobs: night.jobs, repo: night.repo, workflow: night.workflow },
  };
  const file = JSON.stringify(sorted(said), null, 1) + "\n";
  if (new TextEncoder().encode(file).length > 65_536) throw new Error("the file is longer than the app reads");
  return file;
}
