// Both pictures of /how/, for one language: the plan of the drawing, and the rows of the table that says the same.
import { CLOUDS } from "../text/clouds.ts";
import { WORDS } from "../text/recordings.ts";
import type { Lang } from "../text/types.ts";
import { alone } from "./alone.ts";
import { alonePlan, runPlan, type AlonePlan, type Plan } from "./draw.ts";
import { DECLARED, ENVIRONMENTS, GATED, HOURS, NIGHT_TIMES, PRINTS, TERRAFORM, WORKFLOWS, workflow } from "./lab.ts";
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
