import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { alone, WITHOUT_STACK } from "../src/pictures/alone.ts";
import { broken, crosses, runPlan, wrap, WIDTH, CHAR, type Plan } from "../src/pictures/draw.ts";
import { DECLARED, ENVIRONMENTS, environments, FILES, fromRoot, workflowFiles, gated, gateHours, HOURS, NIGHT_TIMES, NOT_YET, PRINTS, print, STACK_FILES, TERRAFORM, WORKFLOWS, workflow } from "../src/pictures/lab.ts";
import { ALONE, approves, run, stands } from "../src/pictures/pictures.ts";
import { readStack } from "../src/pictures/stacks.ts";
import { depths, readJobs, type Job } from "../src/pictures/workflows.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const CLOUDS = ["aws", "azure", "gcp"];
/** Every .tf file of the repo, read from the disk here, by its path from the root: not what installs or caches put there, and not
 * the stacks that make nothing yet (map.test.ts says how long that holds). */
const TF_ON_DISK = readdirSync(new URL("../../../", import.meta.url), { recursive: true, encoding: "utf8" })
  .filter((path) => path.endsWith(".tf") && !/(?:^|\/)(?:node_modules|\.terraform|\.git)\//.test(path) && !NOT_YET.some((stack) => path.startsWith(`${stack}/`)))
  .toSorted();
/** The stacks on the disk: each folder with .tf files, but not a stack's tests. */
const STACKS_ON_DISK = [...new Set(TF_ON_DISK.map((path) => path.slice(0, path.lastIndexOf("/"))))].toSorted();
const BACKEND: Record<string, string> = { aws: "s3", azure: "azurerm", gcp: "gcs" };
const read = (path: string) => readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
const job = (id: string, more: Partial<Job> = {}): Job => ({ id, needs: [], environment: null, secrets: [], clouds: [], deploys: false, reads: [], condition: null, ...more });
/** A workflow with the given jobs, each a list of lines under its name. */
const yaml = (jobs: Record<string, string[]>) => ["name: x", "on: push", "jobs:", ...Object.entries(jobs).flatMap(([id, lines]) => [`  ${id}:`, "    runs-on: ubuntu-24.04", ...lines])].join("\n");

describe("the workflows, as the pictures read them", () => {
  it("reads every workflow of the repo, and the repo has no other", () => {
    const files = import.meta.glob("../../../.github/workflows/*.yml", { query: "?raw", import: "default", eager: true });
    expect(Object.keys(files).map((path) => path.split("/").at(-1)).toSorted()).toEqual(Object.keys(FILES).toSorted());
    // The five that the pictures were drawn from first, in their order; any other after them.
    expect(Object.keys(FILES).slice(0, 5)).toEqual(["site.yml", "nightly-destroy.yml", "sign-in.yml", "cost.yml", "ci.yml"]);
    // A workflow that the owner adds is read, after them, without a change in the code.
    const found = { ...Object.fromEntries(Object.entries(FILES).map(([file, text]) => [`../../../../.github/workflows/${file}`, text])), "../../../../.github/workflows/zz-test-added.yml": "x", "../../../../.github/workflows/aa-test-added.yml": "y" };
    expect(Object.keys(workflowFiles(found))).toEqual([...Object.keys(FILES).slice(0, 5), ...[...Object.keys(FILES).slice(5), "aa-test-added.yml", "zz-test-added.yml"].toSorted()]);
  });

  it("finds in site.yml and nightly-destroy.yml exactly these jobs, needs, environments and clouds", () => {
    // Read by a person from the files on main 9fc1d94, and site.yml again on the branch supersede at 476a91a, not by the code under test.
    const said = (file: string) => workflow(file).jobs.map((one) => [one.id, one.needs.join("+"), one.environment, one.clouds.join("+"), one.deploys]);
    expect(said("site.yml")).toEqual([
      ["supersede", "", null, "", false],
      ["build", "", null, "", false],
      ["cleared-build", "build", null, "", false],
      ["look-azure", "cleared-build", "plan", "azure", false],
      ["look-aws", "cleared-build", "plan", "aws", false],
      ["look-gcp", "cleared-build", "plan", "gcp", false],
      ["deploy-azure", "look-azure+look-aws", "site", "azure", true],
      ["newer-aws", "deploy-azure", null, "", false],
      ["deploy-aws", "look-aws+newer-aws", "site", "aws", true],
      ["newer-gcp", "deploy-aws", null, "", false],
      ["deploy-gcp", "look-gcp+newer-gcp", "site", "gcp", true],
      ["release-gcp", "deploy-gcp", "site", "gcp", true],
      ["seen", "release-gcp", null, "", false],
    ]);
    expect(said("nightly-destroy.yml")).toEqual([
      ["github", "", null, "", false],
      ["aws", "", "nightly-destroy", "aws", false],
      ["azure", "", "nightly-destroy", "azure", false],
      ["gcp", "", "nightly-destroy", "gcp", false],
      ["tell", "github+aws+azure+gcp", null, "", false],
    ]);
    // It takes the look's fingerprint, and the build's files as an artifact.
    expect(workflow("site.yml").jobs.find((one) => one.id === "deploy-aws")!.reads).toEqual(["build", "look-aws", "newer-aws"]);
    // Google's deploy waits for AWS's only for the order: it reads nothing of it.
    expect(workflow("site.yml").jobs.find((one) => one.id === "deploy-gcp")!.reads).toEqual(["build", "look-gcp", "newer-gcp"]);
    // Google's live channel takes the mark through its deploy to the preview channel, and the files.
    expect(workflow("site.yml").jobs.find((one) => one.id === "release-gcp")!.reads).toEqual(["build", "deploy-gcp"]);
    expect(workflow("nightly-destroy.yml").jobs.find((one) => one.id === "tell")!.reads).toEqual(["aws", "azure", "gcp", "github"]);
    // The import: fetch reads with no key, and propose, in its own environment, takes fetch's artifact and output.
    const [fetch, propose] = workflow("import.yml").jobs;
    expect([fetch!.id, fetch!.environment, fetch!.secrets, fetch!.clouds]).toEqual(["fetch", null, [], []]);
    expect([propose!.id, propose!.needs, propose!.environment, propose!.reads, propose!.clouds]).toEqual(["propose", ["fetch"], "import", ["fetch"], []]);
  });

  it("stops at any form that it does not read, instead of leaving something out", () => {
    const ok = yaml({ a: [], b: ["    needs: a"] });
    expect(readJobs(ok, "x", CLOUDS).map((one) => one.needs)).toEqual([[], ["a"]]);
    for (const [bad, why] of [
      [yaml({ a: [], b: ["    needs:", "      - a"] }), /needs of b/],
      [yaml({ a: ["    needs: c"] }), /not there/],
      [yaml({ a: ["    uses: ./.github/workflows/other.yml"] }), /calls another workflow/],
      [yaml({ a: ["    env:", "      X: ${{ secrets[format('A{0}', 1)] }}"] }), /another form/],
      [yaml({ a: ["    secrets: inherit"] }), /calls another workflow/],
      [yaml({ a: ['    "needs": b'], b: [] }), /the key of/],
      [yaml({ a: ["    <<: *defaults"] }), /anchor, alias or merge key/],
      [yaml({ a: ["    env: &shared", "      X: 1"] }), /anchor/],
      [yaml({ a: ["    env:", "      X: ${{ vars.SOMETHING }}"] }), /of no known cloud/],
      [yaml({ a: ["    steps:", "      - uses: actions/cache@v4"] }), /a cache/],
      [yaml({ a: ["    steps:", "      - uses: actions/download-artifact@v4"] }), /without exactly one name/],
      [yaml({ a: ["    steps:", "      - uses: actions/download-artifact@v4", "        with:", "          name: nobody"] }), /not exactly one job uploads/],
      [yaml({ a: [], A: [] }).replace("  A:", "  a:"), /a job twice/],
      ["name: x\nenv:\n  G: ${{ secrets.GCP_PROJECT_ID }}\njobs:\n  a:\n    runs-on: x", /outside the jobs/],
      ["name: x\nenv:\n  G: ${{ vars.GCP_PROJECT_ID }}\njobs:\n  a:\n    runs-on: x", /outside the jobs/],
      [yaml({ a: ["    with:", "      x: 1"] }), /calls another workflow/],
      [yaml({ a: ["    steps:", "      - uses: actions/cache/save@v4"] }), /a cache/],
      [yaml({ a: ["    steps:", "      - uses: 'actions/cache/restore@v4'"] }), /a cache/],
      [yaml({ a: ["    steps:", "      - uses: ./.github/actions/login"] }), /an action of the repo/],
      [yaml({ a: ["    steps:", "      - run: gh run download $GITHUB_RUN_ID -n site"] }), /fetched by a command/],
      [yaml({ a: [], b: ["    needs: a", "    steps:", "      - uses: actions/download-artifact@v4", "        with:", "          name: one", "          name: two"] }), /without exactly one name/],
      [yaml({ a: [], b: ["    steps:", "      - uses: \"actions/download-artifact@v4\"", "        with:", "          name: site"] }), /not exactly one job uploads/],
      [yaml({ a: ["    env:", "      X: ${{ secrets.ORACLE_KEY }}"] }), /of no known cloud/],
      [yaml({ a: ["    env:", "      X: ${{ secrets.CLOUDFLARE_OTHER_TOKEN }}"] }), /of no known cloud/],
      [yaml({ a: ["    env:", "      X: ${{ vars.DNS_SOMETHING }}"] }), /of no known cloud/],
      // A switch in a condition has to be a known name too, and compared with a word.
      [yaml({ a: ["    if: ${{ vars.SOMETHING == 'on' }}"] }), /of no known cloud/],
      [yaml({ a: ["    if: ${{ vars.UNDO != 'on' }}"] }), /another form/],
      [yaml({ a: ["    if: ${{ vars.UNDO == 'on' && secrets.AWS_ROLE_ARN }}"] }), /another form/],
      [yaml({ a: ["    environment: ${{ inputs.where }}"] }), /environment of a/],
      [yaml({ a: [], b: ["    if: needs.a.result == 'success'"] }), /without waiting/],
      [yaml({ a: [], A: [] }), /job name A/],
      ["jobs:\n  a:\n    runs-on: x\njobs:\n  b: {}", /two/],
      [yaml({ a: ["    needs: b"], b: ["    needs: a"] }), /circle/],
    ] as const) {
      expect(() => {
        const jobs = readJobs(bad, "x", CLOUDS);
        depths(jobs);
      }, String(bad)).toThrow(why);
    }
  });

  it("reads the domain's names on Cloudflare as of no cloud, beside the AWS state that the same job reaches", () => {
    const dns = yaml({
      look: ["    environment: plan", "    env:", "      AWS_STATE_BUCKET: ${{ secrets.AWS_STATE_BUCKET }}", "      CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_LOOK_TOKEN }}", "      DNS_COPIES: ${{ vars.DNS_COPIES }}", "      DNS_HOMES: ${{ vars.DNS_HOMES }}", "      DNS_PROOFS: ${{ vars.DNS_PROOFS }}"],
      deploy: ["    needs: look", "    environment: dns", "    env:", "      CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}", "      DNS_DOMAIN: ${{ vars.DNS_DOMAIN }}", "    steps:", "      - run: python3 dns/deploy/deploy.py apply"],
    });
    const [look, deploy] = readJobs(dns, "x", CLOUDS);
    expect(look!.clouds).toEqual(["aws"]);
    expect(look!.secrets).toEqual(["AWS_STATE_BUCKET", "CLOUDFLARE_LOOK_TOKEN", "DNS_COPIES", "DNS_HOMES", "DNS_PROOFS"]);
    expect(deploy!.clouds).toEqual([]);
    expect(deploy!.environment).toBe("dns");
    expect(deploy!.deployed).toBe("dns");
  });

  it("knows a cloud by its secrets and variables in any case, and by its own sign-in action", () => {
    const [upper] = readJobs(yaml({ a: ["    env:", "      X: ${{ Secrets.GCP_PROJECT_ID }}", "      Y: ${{ vars.AWS_REGION }}"] }), "x", CLOUDS);
    expect(upper!.clouds).toEqual(["aws", "gcp"]);
    for (const [action, cloud] of [["aws-actions/configure-aws-credentials", "aws"], ["azure/login", "azure"], ["google-github-actions/auth", "gcp"]]) {
      expect(readJobs(yaml({ a: ["    steps:", `      - uses: ${action}@v4`] }), "x", CLOUDS)[0]!.clouds, action).toEqual([cloud]);
      expect(readJobs(yaml({ a: ["    steps:", `      - uses: "${action}@v4"`] }), "x", CLOUDS)[0]!.clouds, action).toEqual([cloud]);
    }
    // Some commands and literal names reach a cloud without a secret.
    for (const [line, cloud] of [["      ROLE: arn:aws:iam::111122223333:role/x", "aws"], ["      - run: az login --identity", "azure"], ["      - run: gcloud auth login", "gcp"], ["      - run: aws sts get-caller-identity", "aws"]]) {
      expect(readJobs(yaml({ a: ["    env:", line!] }), "x", CLOUDS)[0]!.clouds, line).toEqual([cloud]);
    }
  });

  it("knows what a job takes from the jobs it waits for, in every form, and stops where it takes without waiting", () => {
    const takes = (lines: string[]) => readJobs(yaml({ a: [], b: [], c: ["    needs: [a, b]", ...lines] }), "x", CLOUDS)[2]!.reads;
    expect(takes(["    if: needs.a.result == 'success'"])).toEqual(["a"]);
    expect(takes(["    if: ${{ needs['a'].result == 'success' }}"])).toEqual(["a", "b"]);
    expect(takes(["    env:", "      R: ${{ toJSON(needs) }}"])).toEqual(["a", "b"]);
    expect(takes(["    if: Needs.B.result"])).toEqual(["b"]);
    expect(takes(["    steps:", "      # needs a comment", "      - run: true"])).toEqual([]);
    // An artifact is taken from the job that uploads it, also through the jobs in between.
    const made = yaml({ a: ["    steps:", "      - uses: actions/upload-artifact@v7", "        with:", "          name: site", "          path: out"], b: ["    needs: a"], c: ["    needs: b", "    steps:", "      - uses: actions/download-artifact@v8", "        with:", "          name: site"] });
    expect(readJobs(made, "x", CLOUDS)[2]!.reads).toEqual(["a"]);
    // A step whose `if:` or `name:` comes before its `uses:` is read whole; the step's own name is not the artifact's.
    const late = made.replace("      - uses: actions/upload-artifact@v7", "      - if: ${{ always() }}\n        name: Upload\n        uses: actions/upload-artifact@v7");
    expect(readJobs(late, "x", CLOUDS)[2]!.reads).toEqual(["a"]);
    expect(() => readJobs(late.replace("          name: site\n          path: out", "          path: out"), "x", CLOUDS)).toThrow(/upload of a without exactly one name/);
    expect(() => readJobs(late.replace("        with:\n          name: site\n          path: out", "        with:\n          name: site\n        with:\n          path: out"), "x", CLOUDS)).toThrow(/upload of a without exactly one name/);
    expect(() => readJobs(made.replace("    needs: b\n", ""), "x", CLOUDS)).toThrow(/takes something from a without waiting/);
    expect(readJobs(yaml({ a: ["    steps:", "      - run: python3 site/deploy/deploy.py  apply aws"] }), "x", CLOUDS)[0]!.deploys).toBe(true);
  });

  it("knows a cloud by the start of a secret's name, and no secret of no cloud but the ones it names", () => {
    const [one] = readJobs(yaml({ a: ["    env:", "      A: ${{ secrets.AZURE_CLIENT_ID }}", "      B: ${{ secrets.PRIVATE_TERMS }}", "      C: ${{secrets.AZURE_TENANT_ID}}"] }), "x", CLOUDS);
    expect([one!.clouds, one!.secrets]).toEqual([["azure"], ["AZURE_CLIENT_ID", "AZURE_TENANT_ID", "PRIVATE_TERMS"]]);
    // A comment may speak of secrets.
    expect(readJobs(yaml({ a: ["    # Each job names its own cloud's secrets and no others."] }), "x", CLOUDS)[0]!.secrets).toEqual([]);
  });

  it("reads the approvals that the checks hold GitHub to, the gate's hours, and whether a deploy asks about the night", () => {
    expect([...ENVIRONMENTS.entries()]).toEqual([["plan", false], ["production", true], ["nightly-destroy", false], ["cost", false], ["site", false]]);
    expect(() => environments('ENVIRONMENTS = {"plan": ("plan", "maybe")}', {}, {})).toThrow(/cannot read/);
    expect(() => environments("nothing", {}, {})).toThrow(/ENVIRONMENTS/);
    expect(HOURS).toBe(36);
    expect(read("bootstrap/scripts/github_checks.py")).toContain("MAX_HOURS_SINCE_DESTROY = 36\n");
    expect(() => gateHours("MAX_HOURS_SINCE_DESTROY = 36\nMAX_HOURS_SINCE_DESTROY = 48\n")).toThrow(/two/);
    expect(gated()).toBe(true);
    const deploy = read("site/deploy/deploy.py");
    expect(gated(deploy.replace("check_schedules(REPO", "print(REPO"))).toBe(false);
    expect(gated(deploy.replace('if args.step == "apply":', 'if args.step == "nothing":'))).toBe(false);
    // It has to ask before it signs in to a cloud, not after, and stop at what it hears.
    const ask = '            problems = check_schedules(REPO)\n            if problems:\n                raise Stop("no")\n';
    expect(gated(`if args.step == "apply":\n${ask}        token = sign_in_with_github(`)).toBe(true);
    expect(gated(`if args.step == "apply":\n        token = sign_in_with_github(\n${ask}`)).toBe(false);
    expect(gated(deploy.replace('raise Stop(f"Not deployed, because of the night run', 'print(f"Not deployed, because of the night run'))).toBe(false);
    expect(() => run("en", false)).toThrow(/does not ask about the night/);
    expect(NIGHT_TIMES).toEqual(["02:17", "04:17"]);
    expect(() => approves(job("x", { environment: "staging" }))).toThrow(/not one that the checks know/);
  });
});

describe("A2, the site's run and the night", () => {
  const plans = LANGS.map((lang) => [lang, run(lang)] as const);

  it("has a box for each job and a line for each need, and no other", () => {
    for (const [lang, { plan }] of plans) {
      for (const file of ["site.yml", "nightly-destroy.yml"]) {
        const { jobs } = workflow(file);
        for (const one of jobs) expect(plan.boxes.filter((box) => box.id === one.id && box.name === one.id).length, `${lang} ${one.id}`).toBeGreaterThan(0);
      }
      const jobs = [...workflow("site.yml").jobs, ...workflow("nightly-destroy.yml").jobs];
      expect(plan.boxes.length, lang).toBe(jobs.length);
      const needs = jobs.flatMap((one) => one.needs.map((need) => `${need}>${one.id}`)).toSorted();
      // The names of the night's jobs are those of clouds, and site.yml has none of them, so each pair says which line it is.
      expect(plan.edges.filter((edge) => !edge.dashed).map((edge) => `${edge.from}>${edge.to}`).toSorted(), lang).toEqual(needs);
      expect(plan.edges.filter((edge) => edge.dashed).map((edge) => `${edge.from}>${edge.to}`), lang).toEqual(["gate>deploy-azure", "gate>deploy-aws", "gate>deploy-gcp", "gate>release-gcp"]);
    }
  });

  it("marks what a person approves, in words too, and nothing else", () => {
    for (const [lang, { plan }] of plans) {
      // No job of the site or of the night waits for a person.
      expect(plan.boxes.filter((box) => box.strong).map((box) => box.id), lang).toEqual([]);
      for (const box of plan.boxes) expect(box.note, `${lang} ${box.id}`).toBe(box.strong ? WORDS[lang].how.run.approval : undefined);
    }
  });

  it("puts each line from a box to one below it, crosses no box, and keeps everything inside 320", () => {
    for (const [lang, { plan }] of plans) {
      const box = (id: string) => plan.boxes.find((one) => one.id === id)!;
      for (const edge of plan.edges) {
        const [[, y1], [, y2]] = [edge.points[0]!, edge.points.at(-1)!];
        if (!edge.dashed) expect(y1, `${lang} ${edge.from}`).toBe(box(edge.from).y + box(edge.from).h);
        expect(y2, `${lang} ${edge.to}`).toBeLessThanOrEqual(box(edge.to).y + box(edge.to).h);
        for (const other of plan.boxes) if (other.id !== edge.from && other.id !== edge.to) expect(crosses(edge, other), `${lang} ${edge.from}>${edge.to} ${other.id}`).toBe(false);
      }
      for (const one of [...plan.boxes, ...plan.frames]) expect(one.x >= 0 && one.x + one.w <= WIDTH && one.y >= 0 && one.y + one.h <= plan.height, lang).toBe(true);
      // Each line of a name fits its box: on one line, or broken after its last hyphen, and nothing else.
      for (const one of plan.boxes) {
        for (const line of one.lines) expect(line.length * CHAR + 12, one.id).toBeLessThanOrEqual(one.w);
        expect(one.lines.join(""), one.id).toBe(one.name);
        if (one.lines.length > 1) expect([one.lines.length, one.name.length * CHAR + 12 > one.w, one.lines[0]!.endsWith("-")], one.id).toEqual([2, true, true]);
      }
      // Under each row as much room for the lines as under a row of one line and a word, also where a name takes two lines.
      for (const a of plan.boxes) for (const b of plan.boxes) if (b.y > a.y && b.x < a.x + a.w && a.x < b.x + b.w) expect(b.y - (a.y + a.h), `${lang} ${a.id} ${b.id}`).toBeGreaterThanOrEqual(20);
      // No two boxes on top of each other.
      for (const a of plan.boxes) for (const b of plan.boxes) if (a !== b) expect(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y, `${a.id} ${b.id}`).toBe(true);
    }
  });

  it("puts supersede beside build, and leaves the clouds' boxes as wide as without it", () => {
    for (const [lang, { plan }] of plans) {
      const box = (id: string) => plan.boxes.find((one) => one.id === id)!;
      expect(box("supersede").y, lang).toBe(box("build").y);
      expect(box("supersede").x + box("supersede").w, lang).toBeLessThan(box("build").x);
      expect(plan.edges.some((edge) => edge.from === "supersede" || edge.to === "supersede"), lang).toBe(false);
    }
    // Two jobs of no cloud in a row take no lane from the clouds below them, so each cloud keeps half the row.
    const words = { night: "N", site: "S", approval: "a", gate: "g" };
    const looks = [job("look-azure", { needs: ["build"], clouds: ["azure"] }), job("look-aws", { needs: ["build"], clouds: ["aws"] })];
    const alone = [job("build"), ...looks];
    const beside = [job("supersede"), ...alone];
    const width = (site: Job[]) => runPlan([job("n")], depths([job("n")]), site, depths(site), CLOUDS, () => false, words).boxes.find((one) => one.id === "look-azure")!.w;
    expect(width(beside)).toBe(width(alone));
    // A job of no cloud that shares its row with a cloud's job still has a lane of its own: the night's github beside aws.
    const night = [job("github"), job("aws", { clouds: ["aws"] }), job("azure", { clouds: ["azure"] })];
    const lanes = runPlan(night, depths(night), [job("s")], depths([job("s")]), CLOUDS, () => false, words).boxes;
    expect(new Set(lanes.filter((one) => one.id !== "s").map((one) => one.x)).size).toBe(3);
  });

  it("says the gate with the hours and the clock's times from the files", () => {
    for (const [lang, { plan }] of plans) {
      const words = WORDS[lang].how.run;
      const gate = plan.frames.find((frame) => frame.lines)!;
      expect(gate.lines!.join(" "), lang).toBe(words.gate(HOURS));
      expect(gate.lines!.join(" "), lang).toContain("36");
      expect(plan.frames.map((frame) => frame.file).filter(Boolean)).toEqual(["nightly-destroy.yml", "site.yml"]);
      expect(plan.frames[0]!.title, lang).toBe(words.night(new Intl.ListFormat(lang, { type: "conjunction" }).format(["02:17", "04:17"])));
    }
    expect(wrap("one two three", 7)).toEqual(["one two", "three"]);
    expect(() => wrap("unbreakable", 5)).toThrow(/does not fit/);
  });

  it("has a table with a row for each job, which says the same", () => {
    for (const [lang, { rows }] of plans) {
      const words = WORDS[lang].how.run;
      expect(rows.map((row) => row[0]), lang).toEqual([...workflow("nightly-destroy.yml").jobs, ...workflow("site.yml").jobs].map((one) => one.id));
      const deployAws = rows.find((row) => row[0] === "deploy-aws" && row[1] === "site.yml")!;
      expect(deployAws, lang).toEqual(["deploy-aws", "site.yml", "look-aws, newer-aws", "site", words.no, "AWS", words.yes]);
      expect(rows.find((row) => row[0] === "build")!.slice(2, 4), lang).toEqual(["—", "—"]);
      expect(rows.find((row) => row[0] === "tell")![2], lang).toBe("github, aws, azure, gcp");
    }
  });

  it("stops rather than draw a line through a box, or a name that does not fit", () => {
    const words = { night: "N", site: "S", approval: "a", gate: "g" };
    const long = [job("a-name-much-too-long-for-any-box-of-it")];
    expect(() => runPlan(long, depths(long), [job("s")], depths([job("s")]), CLOUDS, () => false, words)).toThrow(/does not fit/);
    // Two jobs of one cloud in a row, and one below that needs a job two rows up: its line passes the box between.
    const site = [job("a"), job("b", { needs: ["a"] }), job("c", { needs: ["b", "a"] })];
    expect(() => runPlan([job("n")], depths([job("n")]), site, depths(site), CLOUDS, () => false, words)).toThrow(/from a to c crosses b/);
    // In lanes of their own clouds, the same needs pass beside the box.
    const wide = [job("x"), job("y", { needs: ["x"], clouds: ["aws"] }), job("z", { needs: ["x"], clouds: ["azure"] }), job("w", { needs: ["y", "z"], clouds: ["aws"] })];
    const plan: Plan = runPlan([job("n")], depths([job("n")]), wide, depths(wide), CLOUDS, () => false, words);
    expect(plan.boxes.length).toBe(5);
  });

  it("names each file it is drawn from with the start of its SHA-256", () => {
    expect(PRINTS.run.map(({ file }) => file)).toEqual(["site.yml", "nightly-destroy.yml", "github_checks.py", "deploy.py", "site.json"]);
    expect(PRINTS.run[0]!.print).toBe(print(read(".github/workflows/site.yml")));
    expect(print("")).toBe("e3b0c44298fc");
  });
});

describe("A5, each cloud stands alone", () => {
  const flows = WORKFLOWS;
  const declared = DECLARED.map(({ name, clouds }) => ({ name, clouds }));

  it("finds every stack of one cloud, with its state on that cloud", () => {
    // These five at least, and every other folder of .tf files on the disk: each of one cloud, its state on that cloud.
    expect(TERRAFORM).toEqual(expect.arrayContaining([
      { folder: "bootstrap/aws", clouds: ["aws"], state: "s3" },
      { folder: "bootstrap/azure", clouds: ["azure"], state: "azurerm" },
      { folder: "bootstrap/gcp", clouds: ["gcp"], state: "gcs" },
      { folder: "site/infra/aws", clouds: ["aws"], state: "s3" },
      { folder: "site/infra/azure", clouds: ["azure"], state: "azurerm" },
    ]));
    expect(TERRAFORM.map((stack) => stack.folder).toSorted()).toEqual(STACKS_ON_DISK);
    for (const stack of TERRAFORM) expect(stack.state, stack.folder).toBe(BACKEND[stack.clouds[0]!]);
    expect(Object.keys(STACK_FILES).toSorted()).toEqual(TF_ON_DISK);
    // Terraform reads a stack's backend.tf and its overrides too, so they are read as well. The bootstrap writes its backend.tf
    // from a block in its outputs; where both are there, they have to agree.
    const template = 'output "backend_tf" {\n  value = <<-EOT\n    terraform {\n      backend "s3" {}\n    }\n  EOT\n}\n';
    expect(readStack("b", { "outputs.tf": template, "x.tf": 'resource "aws_s3_bucket" "x" {}' }, CLOUDS)).toEqual({ folder: "b", clouds: ["aws"], state: "s3" });
    expect(readStack("b", { "outputs.tf": template, "backend.tf": 'terraform {\n  backend "s3" {}\n}\n' }, CLOUDS).state).toBe("s3");
    expect(() => readStack("b", { "outputs.tf": template, "backend.tf": 'terraform {\n  backend "gcs" {}\n}\n' }, CLOUDS)).toThrow(/differs/);
    expect(() => readStack("b", { "main.tf": 'terraform {\n  backend "s3" {}\n}\n', "override.tf": 'terraform {\n  backend "gcs" {}\n}\n' }, CLOUDS)).toThrow(/two backends/);
    // Lines of nothing but spaces do not slow the reading down: 100,000 of them in well under a second.
    const started = performance.now();
    readStack("s", { "a.tf": "\n".repeat(100_000) + '  backend "s3" {}' }, CLOUDS);
    expect(performance.now() - started).toBeLessThan(1000);
  });

  it("has a band for each cloud and one for none, which together hold every job and stack once", () => {
    expect(ALONE.bands.map((band) => band.id)).toEqual(["aws", "azure", "gcp", ""]);
    const jobs = ALONE.bands.flatMap((band) => band.jobs);
    expect(jobs.toSorted()).toEqual(WORKFLOWS.flatMap(({ file, jobs: own }) => own.map((one) => `${file.replace(".yml", "")} / ${one.id}`)).toSorted());
    expect(ALONE.bands.flatMap((band) => band.stacks).toSorted()).toEqual(TERRAFORM.map((stack) => stack.folder));
    // The five workflows' AWS jobs first, as read by a person; then those of any workflow the owner has added since.
    const AWS_JOBS = ["site / look-aws", "site / deploy-aws", "nightly-destroy / aws", "sign-in / aws", "cost / aws"];
    const added = WORKFLOWS.slice(5).flatMap(({ file, jobs: own }) => own.filter((one) => one.clouds[0] === "aws").map((one) => `${file.replace(".yml", "")} / ${one.id}`));
    expect(ALONE.bands.find((band) => band.id === "aws")!.jobs).toEqual([...AWS_JOBS, ...added]);
    expect(ALONE.orders).toEqual([{ file: "site.yml", later: "deploy-azure", earlier: "look-aws" }, { file: "site.yml", later: "deploy-aws", earlier: "deploy-azure" }, { file: "site.yml", later: "deploy-gcp", earlier: "deploy-aws" }]);
    for (const lang of LANGS) {
      const { plan, rows, orders } = stands(lang);
      expect(plan.bands.map((band) => band.chips.length), lang).toEqual(ALONE.bands.map((band) => band.state.length + band.stacks.length + band.jobs.length));
      expect(rows.length, lang).toBe(4);
      expect(rows[0], lang).toEqual(["AWS", "s3", TERRAFORM.filter((stack) => stack.clouds[0] === "aws").map((stack) => stack.folder).join(", "), [...AWS_JOBS, ...added].join(", ")]);
      expect(rows[3]!.slice(1, 3), lang).toEqual(["—", "—"]);
      expect(plan.bands.map((band) => band.title), lang).toEqual(["AWS", "Azure", "Google Cloud", WORDS[lang].how.alone.none]);
      expect(rows.map((row) => row[0]), lang).toEqual(["AWS", "Azure", "Google Cloud", WORDS[lang].how.alone.none]);
      expect(orders, lang).toEqual(ALONE.orders.map(({ later, earlier }) => WORDS[lang].how.alone.order(later, earlier)));
      for (const band of plan.bands) for (const chip of band.chips) expect(chip.x + chip.w, chip.text).toBeLessThanOrEqual(WIDTH - 8);
    }
  });

  it("stops when a job reaches two clouds, by secrets, variables or a sign-in action", () => {
    for (const lines of [
      ["    env:", "      A: ${{ secrets.AWS_ROLE_ARN }}", "      B: ${{ secrets.AZURE_CLIENT_ID }}"],
      ["    env:", "      A: ${{ secrets.AWS_ROLE_ARN }}", "      B: ${{ Secrets.azure_client_id }}"],
      ["    env:", "      A: ${{ secrets.AWS_ROLE_ARN }}", "    steps:", "      - uses: google-github-actions/auth@v3", "        with:", "          workload_identity_provider: ${{ vars.GCP_WIP }}"],
    ]) expect(() => alone([{ file: "x.yml", jobs: readJobs(yaml({ both: lines }), "x.yml", CLOUDS) }], TERRAFORM, declared, CLOUDS), lines.join()).toThrow(/both reaches aws and (?:azure|gcp)/);
  });

  it("stops when a job takes something from a job of another cloud, or runs only if it succeeded, but not when it only waits", () => {
    const waits = [job("a", { clouds: ["azure"] }), job("b", { clouds: ["aws"], needs: ["a"], condition: "${{ !cancelled() }}" })];
    expect(alone([...flows, { file: "x.yml", jobs: waits }], TERRAFORM, declared, CLOUDS).orders.at(-1)).toEqual({ file: "x.yml", later: "b", earlier: "a" });
    const takes = [job("a", { clouds: ["azure"] }), job("b", { clouds: ["aws"], needs: ["a"], reads: ["a"] })];
    expect(() => alone([{ file: "x.yml", jobs: takes }], TERRAFORM, declared, CLOUDS)).toThrow(/b \(aws\) takes something from a \(azure\)/);
    // Without always() or !cancelled(), GitHub runs it only if the other cloud's job succeeded.
    for (const condition of [null, "${{ github.event_name != 'schedule' }}", "${{ success() }}", "${{ !cancelled() && success() }}", "${{ always() && !failure() }}"]) {
      expect(() => alone([{ file: "x.yml", jobs: [waits[0]!, { ...waits[1]!, condition }] }], TERRAFORM, declared, CLOUDS), String(condition)).toThrow(/b \(aws\) runs only if a \(azure\) succeeded/);
    }
    expect(alone([...flows, { file: "x.yml", jobs: [waits[0]!, { ...waits[1]!, condition: "${{ always() }}" }] }], TERRAFORM, declared, CLOUDS).orders.at(-1)!.later).toBe("b");
    // Through a job of no cloud: it may gather from all, but may not carry one cloud's to another.
    const carried = [job("a", { clouds: ["azure"] }), job("m", { needs: ["a"], reads: ["a"] }), job("b", { clouds: ["aws"], needs: ["m"], reads: ["m"] })];
    expect(() => alone([{ file: "x.yml", jobs: carried }], TERRAFORM, declared, CLOUDS)).toThrow(/b takes, through other jobs, from aws and azure/);
    expect(() => alone([...flows, { file: "x.yml", jobs: carried.slice(0, 2) }], TERRAFORM, declared, CLOUDS)).not.toThrow();
  });

  it("counts a provider block, a resource or a data source by its name, and another stack's state where it is kept", () => {
    const aws = 'terraform {\n  required_providers {\n    aws = { source = "hashicorp/aws" }\n  }\n  backend "s3" {}\n}\n';
    for (const [more, cloud] of [
      ['provider "google" {}', "gcp"],
      ['resource "google_storage_bucket" "x" {}', "gcp"],
      ['data "azurerm_client_config" "x" {}', "azure"],
      ['data "terraform_remote_state" "x" {\n  backend = "azurerm"\n}', "azure"],
      ['ephemeral "azapi_resource_action" "x" {}', "azure"],
    ]) expect(readStack("s", { "a.tf": aws, "b.tf": more! }, CLOUDS).clouds, more).toEqual(["aws", cloud].toSorted((x, y) => CLOUDS.indexOf(x!) - CLOUDS.indexOf(y!)));
    for (const [more, why] of [['resource "oci_bucket" "x" {}', /resource oci_bucket/], ['resource "aws_s3_bucket" "x" {\n  provisioner "local-exec" {\n    command = "gsutil cp x gs://y"\n  }\n}', /provisioner/], ['terraform {\n  backend "s3" {\n    endpoints = { s3 = "https://storage.googleapis.com" }\n  }\n}', /endpoint/], ['data "terraform_remote_state" "x" {\n  backend = "consul"\n}', /backend consul of another stack/], ['resource "x" "y" {}', /form that it does not read/]] as const) {
      expect(() => readStack("s", { "a.tf": aws, "b.tf": more }, CLOUDS), more).toThrow(why);
    }
    expect(readStack("s", { "a.tf": aws, "b.tf": 'resource "random_id" "x" {}' }, CLOUDS).clouds).toEqual(["aws"]);
    expect([fromRoot("../../../infra/aws/main.tf"), fromRoot("../../../../bootstrap/gcp/state.tf")]).toEqual(["site/infra/aws/main.tf", "bootstrap/gcp/state.tf"]);
    expect(() => fromRoot("../../../../../x.tf")).toThrow(/outside the repo/);
  });

  it("stops when a stack names two clouds, none, or keeps its state on another cloud", () => {
    const aws = { "versions.tf": 'terraform {\n  required_providers {\n    aws = { source = "hashicorp/aws" }\n  }\n  backend "s3" {}\n}\n' };
    expect(readStack("s", aws, CLOUDS)).toEqual({ folder: "s", clouds: ["aws"], state: "s3" });
    const both = readStack("s", { ...aws, "b.tf": 'terraform {\n  required_providers {\n    azurerm = { source = "hashicorp/azurerm" }\n  }\n}\n' }, CLOUDS);
    expect(() => alone(flows, [...TERRAFORM, both], declared, CLOUDS)).toThrow(/s names the providers of aws and azure/);
    const elsewhere = readStack("s", { "versions.tf": aws["versions.tf"].replace('backend "s3"', 'backend "gcs"') }, CLOUDS);
    expect(() => alone(flows, [...TERRAFORM, elsewhere], declared, CLOUDS)).toThrow(/aws and gcp/);
    expect(() => alone(flows, [...TERRAFORM, { folder: "s", clouds: [], state: null }], declared, CLOUDS)).toThrow(/no cloud/);
    for (const [files, why] of [
      [{ "a.tf": 'x = { source = "hashicorp/oci" }' }, /provider hashicorp\/oci/],
      [{ "a.tf": 'provider "oci" {}' }, /provider block oci/],
      [{ "a.tf": 'module "x" { source = "hashicorp/aws" }' }, /module/],
      [{ "a.tf": '  backend "consul" {}' }, /backend consul/],
      [{ "a.tf": '  backend "s3" {}', "b.tf": '  backend "s3" {}' }, /two backends/],
    ] as const) expect(() => readStack("s", files, CLOUDS), String(why)).toThrow(why);
    // A comment may name anything.
    expect(readStack("s", { "a.tf": '# provider "oci" {}\n// source = "hashicorp/oci"\n  backend "s3" {}' }, CLOUDS)).toEqual({ folder: "s", clouds: ["aws"], state: "s3" });
  });

  it("takes a stack of one cloud at <name>/infra, and lists one whose deploy is in none of the workflows yet", () => {
    const one = (folder: string, cloud: string) => ({ folder, clouds: [cloud], state: BACKEND[cloud]! });
    const feed = [...declared, { name: "feed", clouds: ["azure"] }];
    expect(alone(flows, [...TERRAFORM, one("feed/infra", "azure")], feed, CLOUDS).waiting).toEqual([...ALONE.waiting, "feed"]);
    expect(() => alone(flows, [...TERRAFORM, one("feed/infra", "aws")], feed, CLOUDS)).toThrow(/feed\/infra names another cloud than its own/);
    expect(() => alone(flows, [...TERRAFORM, one("feed/infra", "azure"), one("feed/infra/azure", "azure")], feed, CLOUDS)).toThrow(/feed: the folders are not one for each of its clouds/);
    // Named, with no folder yet: not deployed yet. A folder of a stack by a name that stacks.json does not have stops the build.
    expect(alone(flows, TERRAFORM, feed, CLOUDS).waiting).toEqual([...ALONE.waiting, "feed"]);
    expect(() => alone(flows, [...TERRAFORM, one("fed/infra", "azure")], feed, CLOUDS)).toThrow(/fed\/infra is a stack that stacks.json does not name/);
    // Once a workflow runs its deploy, it is held to one deploy on its cloud, as the site is.
    const deploys = [...flows, { file: "feed.yml", jobs: [job("deploy", { clouds: ["azure"], deploys: true, deployed: "feed" })] }];
    expect(alone(deploys, [...TERRAFORM, one("feed/infra", "azure")], feed, CLOUDS).waiting).toEqual(ALONE.waiting);
    const elsewhere = [...flows, { file: "feed.yml", jobs: [job("deploy", { clouds: ["aws"], deploys: true, deployed: "feed" })] }];
    expect(() => alone(elsewhere, [...TERRAFORM, one("feed/infra", "azure")], feed, CLOUDS)).toThrow(/feed: not one deploy of its own on azure/);
    // A deploy of the site's own script is the site's, and of no other stack.
    expect(workflow("site.yml").jobs.filter((one) => one.deploys).map((one) => one.deployed)).toEqual(["site", "site", "site", "site"]);
  });

  it("lists, on this tree, exactly the stacks of stacks.json whose deploy is in none of the workflows", () => {
    const run = Object.values(FILES).join("\n");
    expect(ALONE.waiting).toEqual(DECLARED.map((one) => one.name).filter((name) => !new RegExp(`\\b${name}/deploy/deploy\\.py\\s+apply\\b`).test(run)));
    for (const lang of LANGS) expect(stands(lang).waiting, lang).toBe(ALONE.waiting.length === 0 ? null : WORDS[lang].how.alone.waiting(new Intl.ListFormat(lang === "en" ? "en-GB" : lang, { type: "conjunction" }).format(ALONE.waiting)));
  });

  it("stops when a copy of the site has no folder, no deploy, or two, of its own", () => {
    expect(() => alone(flows, TERRAFORM.filter((stack) => stack.folder !== "site/infra/azure"), declared, CLOUDS)).toThrow(/folders/);
    expect(() => alone(flows, TERRAFORM, [{ name: "site", clouds: ["aws", "azure", "gcp"] }], CLOUDS)).toThrow(/folders/);
    const noDeploy = flows.map((flow) => ({ ...flow, jobs: flow.jobs.map((one) => (one.id === "deploy-aws" ? { ...one, deploys: false } : one)) }));
    expect(() => alone(noDeploy, TERRAFORM, declared, CLOUDS)).toThrow(/not one deploy of its own on aws/);
    const twice = [...flows, { file: "x.yml", jobs: [job("again", { clouds: ["aws"], deploys: true })] }];
    expect(() => alone(twice, TERRAFORM, declared, CLOUDS)).toThrow(/not one deploy of its own on aws/);
    const mixed = TERRAFORM.map((stack) => (stack.folder === "site/infra/aws" ? { ...stack, clouds: ["azure"], state: "azurerm" } : stack));
    expect(() => alone(flows, mixed, declared, CLOUDS)).toThrow(/another cloud than its own/);
    const nowhere = [...flows, { file: "x.yml", jobs: [job("anywhere", { deploys: true })] }];
    expect(() => alone(nowhere, TERRAFORM, declared, CLOUDS)).toThrow(/a deploy of no cloud/);
    expect(() => alone(flows, [...TERRAFORM, { folder: "s", clouds: ["aws"], state: null }], declared, CLOUDS)).toThrow(/s says nowhere where its state is/);
  });

  it("holds a copy without a stack to a deploy to a preview and one after it to live on its cloud, and to no folder there", () => {
    // What deploy.py says: Google has a look and a deploy, and no stack of Terraform.
    const deploy = read("site/deploy/deploy.py");
    expect(deploy).toMatch(/^LOOK = \{"aws": look_aws, "azure": look_azure, "gcp": look_gcp\}$/m);
    expect(deploy.slice(deploy.indexOf("STACK = {"), deploy.indexOf("TYPES = {"))).not.toMatch(/"gcp"/);
    expect(WITHOUT_STACK).toEqual({ site: ["gcp"] });
    for (const [name, clouds] of Object.entries(WITHOUT_STACK)) for (const cloud of clouds) expect(TERRAFORM.some((stack) => stack.folder.startsWith(`${name}/infra/${cloud}`)), cloud).toBe(false);
    const without = (id: string) => flows.map((flow) => ({ ...flow, jobs: flow.jobs.filter((one) => one.id !== id) }));
    const unneeded = (flow: (typeof flows)[number]) => ({ ...flow, jobs: flow.jobs.map((one) => (one.id === "release-gcp" ? { ...one, needs: one.needs.filter((need) => need !== "deploy-gcp"), reads: [] } : one)) });
    expect(() => alone(without("release-gcp"), TERRAFORM, declared, CLOUDS)).toThrow(/not one deploy to a preview and one after it to live on gcp/);
    expect(() => alone(without("release-gcp").map((flow) => ({ ...flow, jobs: flow.jobs.filter((one) => one.id !== "deploy-gcp") })), TERRAFORM, declared, CLOUDS)).toThrow(/not one deploy to a preview and one after it to live on gcp/);
    // The second has to wait for the first, or it could put live what nobody has seen.
    expect(() => alone(flows.map(unneeded), TERRAFORM, declared, CLOUDS)).toThrow(/not one deploy to a preview and one after it to live on gcp/);
    const twice = [...flows, { file: "x.yml", jobs: [job("again", { clouds: ["gcp"], deploys: true })] }];
    expect(() => alone(twice, TERRAFORM, declared, CLOUDS)).toThrow(/not one deploy to a preview and one after it to live on gcp/);
    // A folder that stacks.json does not ask for stops at the folders; one that it does ask for, at the copy.
    const gcpStack = [...TERRAFORM, { folder: "site/infra/gcp", clouds: ["gcp"], state: "gcs" }];
    expect(() => alone(flows, gcpStack, declared, CLOUDS)).toThrow(/folders/);
    const onGoogle = declared.map((one) => (one.name === "site" ? { ...one, clouds: [...one.clouds, "gcp"] } : one));
    expect(() => alone(flows, gcpStack, onGoogle, CLOUDS)).toThrow(/a copy on gcp without a stack has a stack there/);
    expect(() => alone(flows, TERRAFORM, declared, CLOUDS)).not.toThrow();
  });

  it("breaks a name that does not fit after its last hyphen, and only there", () => {
    expect(broken("build", 80)).toEqual(["build"]);
    expect(broken("look-azure", 80)).toEqual(["look-", "azure"]);
    expect(broken("deploy-azure", 80)).toEqual(["deploy-", "azure"]);
    expect(broken("look-at-azure", 80)).toEqual(["look-at-", "azure"]);
    for (const name of ["lookazurenohyphen", "-azurelongname", "lookazurelong-", "a-much-too-long-last-partofit"]) expect(() => broken(name, 80), name).toThrow(/does not fit its box/);
  });

  it("names each file it is drawn from with the start of its SHA-256", () => {
    expect(PRINTS.alone.map(({ file }) => file)).toEqual([...Object.keys(FILES), "stacks.json", ".tf"]);
    expect(PRINTS.alone.at(-1)!.tf).toBe(TF_ON_DISK.length);
    for (const lang of LANGS) expect(stands(lang).files.at(-1), lang).toEqual({ file: WORDS[lang].how.run.joined(TF_ON_DISK.length), print: PRINTS.alone.at(-1)!.print, words: true });
    expect(PRINTS.alone.find(({ file }) => file === "stacks.json")!.print).toBe(print(read("stacks.json")));
    for (const { file, print: said } of PRINTS.alone.filter((one) => one.file.endsWith(".yml"))) expect(said, file).toBe(print(read(`.github/workflows/${file}`)));
    // The .tf files, read from the disk here, one after the other in the order of their paths.
    const paths = Object.keys(STACK_FILES).toSorted();
    expect(PRINTS.alone.at(-1)!.print).toBe(print(paths.map((path) => read(path)).join("")));
  });
});
