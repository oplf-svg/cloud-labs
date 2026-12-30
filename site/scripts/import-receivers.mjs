// Turns the public logs of the receivers' deploys into recordings: whether each receiver refused a stranger's delivery, as its
// deploy asked it right after the apply (spec: "The lines a receiver's deploy prints after asking its receiver as a stranger").
//
//   node scripts/import-receivers.mjs
//
// It needs gh, signed in to any account. Only the three lines of the spec are taken, and of what came only whether it was
// right. Anything else in their place stops the import. The image that answered is kept only after its attestation was
// checked here. Until the deploys print these lines, nothing is kept.
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { gh, logs } from "./import-runs.mjs";

const SOURCE = "oplf-svg/cloud-labs";
const IMAGES = "ghcr.io/oplf-svg/webhook-platform";
const FILE = new URL("../packages/core/data/receiver-runs.json", import.meta.url);

/** The workflow that deploys each cloud's receiver. Its job `deploy` asks the receiver. */
export const WORKFLOWS = { azure: "live.yml", aws: "live-aws.yml", gcp: "live-gcp.yml" };
/** What the deploy says that it sent, and the answer that has to come. In this order. */
export const SAID = { "a delivery with a wrong signature": "refused", "a delivery without a signature": "malformed" };
export const HEAD = "The receiver, asked as a stranger:";
/** A receiver that is off is not asked, and shows nothing. */
export const OFF = "The receiver is off, so it was not asked as a stranger.";
/** What a wrong answer may say that came: never a body, an address or an id. */
const GOT = /^(?:HTTP \d{3}|HTTP (?:401|400), another answer|no answer)$/;
const LINE = /^deploy\t[^\t]*\t(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z) (.*)$/;
const IMAGE = /^The image (sha256:[0-9a-f]{64}) was built and signed by webhook-platform, from main at [0-9a-f]{12}\.$/;
const STRANGER = new RegExp(`^(?:ok  |FAIL) (?:${Object.keys(SAID).join("|")}):`);

/** Reads what one deploy's log says: the checks of its lane, and the image that it says it deployed. */
export function parseLog(lane, log) {
  if (!(lane in WORKFLOWS)) throw new Error(`unknown lane ${lane}`);
  const lines = log.split("\n").map((line) => LINE.exec(line.trimEnd())).filter(Boolean).map(([, time, words]) => ({ time: Date.parse(time), words }));
  const images = [...new Set(lines.map(({ words }) => IMAGE.exec(words)?.[1]).filter(Boolean))];
  if (images.length > 1) throw new Error(`the deploy to ${lane} named two images`);
  const heads = lines.flatMap(({ words }, i) => (words === HEAD ? [i] : []));
  if (heads.length > 1) throw new Error(`the deploy to ${lane} asked as a stranger twice`);
  const said = lines.filter(({ words }) => STRANGER.test(words));
  if (heads.length === 0) {
    if (said.length > 0) throw new Error("a line of the log is not in the expected form, so nothing was imported");
    return { checks: [], image: images[0] ?? null };
  }
  if (lines.some(({ words }) => words === OFF)) throw new Error(`the deploy to ${lane} says both that it asked and that it did not`);
  const after = lines.slice(heads[0] + 1, heads[0] + 1 + Object.keys(SAID).length);
  if (said.length !== Object.keys(SAID).length || after.length !== said.length) throw new Error("a line of the log is not in the expected form, so nothing was imported");
  const checks = Object.entries(SAID).map(([what, wanted], i) => {
    const { time, words } = after[i];
    const ok = words === `ok   ${what}: ${wanted}`;
    const got = words.startsWith(`FAIL ${what}: `) && words.endsWith(`, should be ${wanted}`) ? words.slice(`FAIL ${what}: `.length, -`, should be ${wanted}`.length) : null;
    if (!ok && (got === null || !GOT.test(got))) throw new Error("a line of the log is not in the expected form, so nothing was imported");
    return { lane, time, what, got: ok ? "yes" : "error", ok, ...(ok ? {} : { wanted: "yes" }) };
  });
  return { checks, image: images[0] ?? null };
}

/** How the job ended has to fit its answers. A red job that asked nothing stopped before, or in the apply: nothing to keep. */
export function agree(lane, job, checks) {
  const wrong = checks.some((check) => !check.ok);
  if (job.conclusion === "success" && wrong) throw new Error(`the deploy to ${lane} ended in another way than its answers say`);
  if (job.conclusion !== "success" && checks.length > 0 && !wrong) throw new Error(`the deploy to ${lane} ended in another way than its answers say`);
  return checks;
}

/** Whether GitHub holds an attestation of webhook-platform for this image. `ask` is gh, or a stand-in for it. */
export function attested(ask, digest) {
  if (!/^sha256:[0-9a-f]{64}$/.test(digest)) return false;
  try {
    ask("attestation", "verify", `oci://${IMAGES}@${digest}`, "--repo", "oplf-svg/webhook-platform");
    return true;
  } catch (problem) {
    // Anything but "there is none" or "it does not hold" is not an answer: a run kept without its image is never asked again.
    if (!problem.none) throw problem;
    return false;
  }
}

/** What is on file, and every attempt on main of each receiver's deploy that came since and asked its receiver, the oldest first. */
export function collect(ask = gh, old = []) {
  const runs = [...old];
  for (const [lane, workflow] of Object.entries(WORKFLOWS)) {
    const list = JSON.parse(ask("run", "list", "--repo", SOURCE, "--workflow", workflow, "--branch", "main", "--limit", "200", "--json", "databaseId,number,attempt,event,headBranch"));
    // The clock deploys nothing, and a pull request reaches no cloud.
    for (const { databaseId, number, attempt: attempts } of list.filter(({ event, headBranch }) => headBranch === "main" && ["push", "workflow_dispatch"].includes(event))) {
      for (let attempt = 1; attempt <= attempts; attempt += 1) {
        if (runs.some((run) => run.workflow === workflow && run.number === number && run.attempt === attempt)) continue;
        const info = JSON.parse(ask("run", "view", `${databaseId}`, "--repo", SOURCE, "--attempt", `${attempt}`, "--json", "headSha,startedAt,status,jobs"));
        if (info.status !== "completed") continue;
        const job = info.jobs.find(({ name }) => name === "deploy");
        if (!job) continue;
        const { checks, image } = parseLog(lane, logs(ask, SOURCE, [job]));
        agree(lane, job, checks);
        if (checks.length === 0) continue;
        const first = Math.min(...checks.map(({ time }) => time));
        runs.push({
          workflow, number, attempt, url: `https://github.com/${SOURCE}/actions/runs/${databaseId}/attempts/${attempt}`, commit: info.headSha.slice(0, 7), date: info.startedAt,
          ...(image && attested(ask, image) ? { image } : {}),
          checks: checks.map(({ time, ...check }) => ({ at: time - first, ...check })),
        });
      }
    }
  }
  return { repo: SOURCE, runs: runs.toSorted((a, b) => a.date.localeCompare(b.date) || a.workflow.localeCompare(b.workflow)) };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const all = collect(gh, JSON.parse(readFileSync(FILE, "utf8")).runs);
  writeFileSync(FILE, JSON.stringify(all, null, 1) + "\n");
  for (const run of all.runs) console.log(`${run.workflow} run ${run.number}, attempt ${run.attempt} ${run.commit}: ${run.checks.filter((check) => check.ok).length} of ${run.checks.length} as intended${run.image ? ", signed image" : ""}`);
  console.log(`${all.runs.length} deploys that asked their receiver`);
}
