// Both pictures of /how/, for one language: the plan of the drawing, and the rows of the table that says the same.
import { CLOUDS } from "../text/clouds.ts";
import { WORDS } from "../text/recordings.ts";
import type { Lang } from "../text/types.ts";
import { alone } from "./alone.ts";
import { alonePlan, runPlan, type AlonePlan, type Plan } from "./draw.ts";
import { BRANCH, DECLARED, ENVIRONMENTS, GATED, HOURS, NIGHT_TIMES, PRINTS, RESOURCES, TERRAFORM, TIERS, WORKFLOWS, workflow } from "./lab.ts";
import { mapSheet, type Sheet } from "./map.ts";
import { kindOf, type Resource } from "./resources.ts";
import { depths, type Job } from "./workflows.ts";

const IDS = CLOUDS.map(({ id }) => id);
const name = (id: string) => CLOUDS.find((cloud) => cloud.id === id)!.name;

/** Whether a person approves each job of an environment. An environment that the checks do not know stops the build. */
export function approves(job: Job, environments = ENVIRONMENTS): boolean {
  if (job.environment === null) return false;
  const wanted = environments.get(job.environment);
  if (wanted === undefined) throw new Error(`the environment ${job.environment} of ${job.id} is not one that the checks know`);
  return wanted;
}

const NIGHT = workflow("nightly-destroy.yml");
const SITE = workflow("site.yml");

export interface Picture<P> {
  plan: P;
  /** The files it is drawn from, each with the start of its SHA-256. `words`: a description in words, not a file's name. */
  files: { file: string; print: string; words?: boolean }[];
}

export function run(lang: Lang, gate = GATED): Picture<Plan> & { rows: string[][] } {
  // A deploy that does not ask about the night would make the dashed lines a lie.
  if (!gate) throw new Error("deploy.py does not ask about the night before it changes a cloud");
  const { run: words } = WORDS[lang].how;
  const times = new Intl.ListFormat(lang, { type: "conjunction" }).format(NIGHT_TIMES);
  const plan = runPlan(NIGHT.jobs, depths(NIGHT.jobs), SITE.jobs, depths(SITE.jobs), IDS, (job) => approves(job), {
    night: words.night(times),
    site: words.site,
    approval: words.approval,
    gate: words.gate(HOURS),
  });
  const rows = [NIGHT, SITE].flatMap(({ file, jobs }) =>
    jobs.map((job) => [job.id, file, job.needs.join(", ") || "—", job.environment ?? "—", approves(job) ? words.yes : words.no, job.clouds.map(name).join(", ") || "—", job.deploys ? words.yes : words.no]),
  );
  return { plan, files: PRINTS.run, rows };
}

export const ALONE = alone(WORKFLOWS, TERRAFORM, DECLARED, IDS);

export function stands(lang: Lang): Picture<AlonePlan> & { rows: string[][]; orders: string[]; waiting: string | null } {
  const { alone: words } = WORDS[lang].how;
  const title = (id: string) => (id === "" ? words.none : name(id));
  const plan = alonePlan(ALONE.bands.map((band) => ({ ...band, title: title(band.id) })), { none: words.none, state: words.state });
  const rows = ALONE.bands.map((band) => [title(band.id), band.state.join(", ") || "—", band.stacks.join(", ") || "—", band.jobs.join(", ")]);
  const orders = ALONE.orders.map(({ later, earlier }) => words.order(later, earlier));
  const files = PRINTS.alone.map((one) => (one.tf === undefined ? { file: one.file, print: one.print } : { file: WORDS[lang].how.run.joined(one.tf), print: one.print, words: true }));
  const waiting = ALONE.waiting.length > 0 ? words.waiting(new Intl.ListFormat(lang === "en" ? "en-GB" : lang, { type: "conjunction" }).format(ALONE.waiting)) : null;
  return { plan, files, rows, orders, waiting };
}

/** What the night does with a stack, by stacks.json: a stack's folder is <name>/infra/<cloud>. */
export function nightOf(folder: string, declared = DECLARED): "stays" | "destroyed" | "unlisted" | "byHand" {
  // The bootstrap is applied by hand, and keeps its state outside what the night judges.
  if (/^bootstrap\/[a-z0-9-]+$/.test(folder)) return "byHand";
  const hit = /^([a-z0-9-]+)\/infra\/([a-z0-9-]+)$/.exec(folder);
  const stack = hit ? declared.find((one) => one.name === hit[1] && one.clouds.includes(hit[2]!)) : undefined;
  if (!stack) return "unlisted";
  if (stack.night !== "stays" && stack.night !== "destroyed") throw new Error(`stacks.json: ${stack.name} is "${stack.night}" at night, which the map cannot say`);
  return stack.night;
}

/** Every resource has exactly one place on its cloud's map, and nothing else has one: else the build stops, as the page says. */
export function placedOnce(sheet: Sheet, own: Resource[], cloud: string): void {
  const placed = sheet.rects.flatMap((rect) => [rect.key, ...(rect.parts ?? [])]).filter(Boolean).toSorted();
  const wanted = own.map((one) => `${one.stack}/${one.type}.${one.name}`).toSorted();
  if (placed.join() !== wanted.join()) throw new Error(`the map of ${cloud} has not exactly one box for each resource`);
}

export interface CloudMap {
  cloud: string;
  name: string;
  sheet: Sheet;
  rows: string[][];
}

/** The files that the maps are drawn from, as for the bands. */
export const mapFiles = (lang: Lang): Picture<null>["files"] => PRINTS.map.map((one) => (one.tf === undefined ? { file: one.file, print: one.print } : { file: WORDS[lang].how.run.joined(one.tf), print: one.print, words: true }));

/** A3: one map for each cloud that has stacks, with a table that says the same. */
export function maps(lang: Lang, resources = RESOURCES, declared = DECLARED): CloudMap[] {
  const { map: words } = WORDS[lang].how;
  return CLOUDS.filter(({ id }) => TERRAFORM.some((stack) => stack.clouds[0] === id)).map(({ id, name: cloudName }) => {
    // The bootstrap first, then what stands on it.
    const stacks = TERRAFORM.filter((stack) => stack.clouds[0] === id).map((stack) => stack.folder).toSorted((a, b) => Number(!a.startsWith("bootstrap/")) - Number(!b.startsWith("bootstrap/")) || (a < b ? -1 : 1));
    const own = resources.filter((one) => stacks.includes(one.stack));
    const sheet = mapSheet(own, stacks, TIERS, {
      kind: words.kind,
      night: (folder) => words[nightOf(folder, declared)],
      trust: words.trust(BRANCH),
      tier: words.tier,
    });
    placedOnce(sheet, own, cloudName);
    const rows = own.map((one) => [`${one.type}.${one.name}`, one.stack, words.kind[kindOf(one.type)!], [one.many, ...one.settings].filter(Boolean).join("; ") || "—", one.parent ?? "—"]);
    return { cloud: id, name: cloudName, sheet, rows };
  });
}
