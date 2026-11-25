import workflow from "../../../../.github/workflows/nightly-destroy.yml?raw";
import { CLAIMS } from "./claims.ts";
import { standing, WORLD } from "./stages.ts";
import { statusFile, type Night } from "./status.ts";

/** The run that has to end well each time: its jobs are read from its own file, so that one more is noticed. */
export const NIGHT: Night = {
  jobs: [...(workflow.split("\njobs:\n")[1] ?? "").matchAll(/^  ([a-z][a-z-]*):$/gm)].map(([, name]) => name!).toSorted(),
  repo: "oplf-svg/cloud-labs",
  workflow: "nightly-destroy.yml",
};

export const STATUS = statusFile(CLAIMS.map((claim) => ({ id: claim.id, project: claim.project, text: claim.claim, standing: standing(claim) })), WORLD, NIGHT);
export const AS_OF: string = JSON.parse(STATUS).as_of;
