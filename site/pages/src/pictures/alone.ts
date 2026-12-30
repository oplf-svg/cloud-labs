// A5, each cloud stands alone (the owner's rule of 1 December: nothing goes from one cloud to another). Checked on the files
// when the site is built: if one of these rules breaks, the build stops, and no picture says something that is not so.
import type { Stack } from "./stacks.ts";
import type { Job } from "./workflows.ts";

export interface Flow {
  file: string;
  jobs: Job[];
}
export interface Declared {
  name: string;
  clouds: string[];
}
export interface Order {
  file: string;
  later: string;
  earlier: string;
}
export interface Alone {
  /** For each cloud, and "" for none: the places of its state, its stacks and its jobs (file / job). */
  bands: { id: string; state: string[]; stacks: string[]; jobs: string[] }[];
  /** Where a job of one cloud waits for a job of another, only for the order: it reads nothing of it. */
  orders: Order[];
  /** The stacks that stacks.json names whose deploy is in none of this repo's workflows yet. */
  waiting: string[];
}

const label = (file: string, job: string) => `${file.replace(/\.yml$/, "")} / ${job}`;

/**
 * Copies of a stack that no Terraform stack holds: deploy.py makes their place itself, through the cloud's own API, and the
 * night has nothing of them to keep or destroy. The site's copy on Google is a site of Firebase Hosting in a project of its own.
 * Each has no folder, and exactly two deploys of its own on that cloud: the first to a preview channel, the second, which
 * waits for it, to the live one, once the preview answers with this run's files.
 */
export const WITHOUT_STACK: Record<string, string[]> = { site: ["gcp"] };

/** Whether GitHub runs this job even when one that it waits for did not succeed. */
const onItsOwn = ({ condition }: Job) => /\balways\(\)|!\s*cancelled\(\)/i.test(condition ?? "") && !/\b(?:success|failure)\(\)/i.test(condition ?? "");

export function alone(flows: Flow[], stacks: Stack[], declared: Declared[], clouds: string[]): Alone {
  const orders: Order[] = [];
  for (const { file, jobs } of flows) {
    for (const job of jobs) {
      if (job.clouds.length > 1) throw new Error(`${file}: ${job.id} reaches ${job.clouds.join(" and ")}`);
      for (const need of job.needs) {
        const other = jobs.find((one) => one.id === need)!;
        if (job.clouds.length === 0 || other.clouds.length === 0 || job.clouds[0] === other.clouds[0]) continue;
        // A job of another cloud may only go before it: nothing of it, no result, output or artifact, may reach this one.
        if (job.reads.includes(need)) throw new Error(`${file}: ${job.id} (${job.clouds[0]}) takes something from ${need} (${other.clouds[0]})`);
        // Without always() or !cancelled(), GitHub runs it only if that job succeeded: it would depend on the other cloud.
        if (!onItsOwn(job)) throw new Error(`${file}: ${job.id} (${job.clouds[0]}) runs only if ${need} (${other.clouds[0]}) succeeded`);
        orders.push({ file, later: job.id, earlier: need });
      }
      // What it takes from, and what those took from, all the way back: a job of no cloud may not carry one cloud's to another.
      // A job that reaches no cloud may gather from all of them, as tell does for its issue on GitHub.
      const from = new Set<string>(job.clouds);
      const walk = (id: string, seen: string[]) => {
        for (const taken of jobs.find((one) => one.id === id)!.reads) {
          if (seen.includes(taken)) continue;
          for (const cloud of jobs.find((one) => one.id === taken)!.clouds) from.add(cloud);
          walk(taken, [...seen, taken]);
        }
      };
      walk(job.id, [job.id]);
      if (job.clouds.length > 0 && from.size > 1) throw new Error(`${file}: ${job.id} takes, through other jobs, from ${[...from].join(" and ")}`);
      // And what it waits for through a job of no cloud that only asks something in between: still only for the order.
      for (const between of job.needs.map((need) => jobs.find((one) => one.id === need)!).filter((one) => job.clouds.length > 0 && one.clouds.length === 0)) {
        for (const need of between.needs) {
          const other = jobs.find((one) => one.id === need)!;
          if (other.clouds.length === 0 || job.clouds[0] === other.clouds[0]) continue;
          if (!onItsOwn(job) || !onItsOwn(between)) throw new Error(`${file}: ${job.id} (${job.clouds[0]}) runs only if ${need} (${other.clouds[0]}) succeeded`);
          orders.push({ file, later: job.id, earlier: need });
        }
      }
    }
  }
  for (const stack of stacks) {
    if (stack.clouds.length !== 1) throw new Error(`${stack.folder} names ${stack.clouds.length === 0 ? "no cloud" : `the providers of ${stack.clouds.join(" and ")}`}`);
    if (!stack.state) throw new Error(`${stack.folder} says nowhere where its state is`);
  }
  // Every stack that the night knows of has one folder for each of its clouds, of that cloud alone: <name>/infra/<cloud>, or
  // <name>/infra for a stack of one cloud. And a deploy of its own on each, where its deploy is in this repo's workflows.
  const waiting: string[] = [];
  for (const { name, clouds: on } of declared) {
    const folders = stacks.filter((stack) => stack.folder === `${name}/infra` || stack.folder.startsWith(`${name}/infra/`));
    // Named, and not written yet: there is nothing of it to draw or to deploy.
    if (folders.length === 0) {
      waiting.push(name);
      continue;
    }
    const single = on.length === 1 && folders.length === 1 && folders[0]!.folder === `${name}/infra`;
    const wanted = single ? [`${name}/infra`] : on.map((cloud) => `${name}/infra/${cloud}`).toSorted();
    if (folders.map((stack) => stack.folder).toSorted().join() !== wanted.join()) throw new Error(`${name}: the folders are not one for each of its clouds`);
    for (const stack of folders) if (stack.clouds[0] !== (single ? on[0] : stack.folder.split("/").at(-1))) throw new Error(`${stack.folder} names another cloud than its own`);
    // A deploy belongs to the stack whose script it runs.
    const deploys = flows.flatMap(({ jobs }) => jobs.filter((job) => job.deploys && (job.deployed === undefined || job.deployed === name)));
    if (deploys.length === 0 && !flows.some(({ jobs }) => jobs.some((job) => job.deployed === name))) {
      waiting.push(name);
      continue;
    }
    const copies = WITHOUT_STACK[name] ?? [];
    for (const cloud of copies) if (on.includes(cloud) || folders.some((stack) => stack.clouds[0] === cloud)) throw new Error(`${name}: a copy on ${cloud} without a stack has a stack there`);
    for (const cloud of on) if (deploys.filter((job) => job.clouds[0] === cloud).length !== 1) throw new Error(`${name}: not one deploy of its own on ${cloud}`);
    for (const cloud of copies) {
      const [first, second, ...more] = deploys.filter((job) => job.clouds[0] === cloud);
      if (!first || !second || more.length > 0 || !second.needs.includes(first.id)) throw new Error(`${name}: not one deploy to a preview and one after it to live on ${cloud}`);
    }
    if (deploys.length !== on.length + 2 * copies.length) throw new Error(`${name}: a deploy of no cloud`);
  }
  // And no folder of a stack outside the bootstrap that stacks.json does not name: a folder by another name is found here.
  const named = (folder: string) => declared.some(({ name }) => folder === `${name}/infra` || folder.startsWith(`${name}/infra/`));
  for (const stack of stacks) if (!stack.folder.startsWith("bootstrap/") && !named(stack.folder)) throw new Error(`${stack.folder} is a stack that stacks.json does not name`);
  const bands = [...clouds, ""].map((id) => ({
    id,
    state: [...new Set(stacks.filter((stack) => stack.clouds[0] === id).map((stack) => stack.state!))].toSorted(),
    stacks: stacks.filter((stack) => stack.clouds[0] === id).map((stack) => stack.folder),
    jobs: flows.flatMap(({ file, jobs }) => jobs.filter((job) => (job.clouds[0] ?? "") === id).map((job) => label(file, job.id))),
  }));
  return { bands: bands.filter((band) => band.id === "" || band.jobs.length + band.stacks.length > 0), orders, waiting };
}
