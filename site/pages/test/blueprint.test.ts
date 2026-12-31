import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { WITHOUT_STACK } from "../src/pictures/alone.ts";
import { blueprint, crossings, finalDeploy, linksOf, nodesOf, projectOf, STACK_PROJECTS, stagesOf } from "../src/pictures/blueprint.ts";
import { WIDTH } from "../src/pictures/draw.ts";
import { MADE_BY_DEPLOY, madeByDeploy, RESOURCES, STACK_FILES, TERRAFORM, WORKFLOWS, workflow } from "../src/pictures/lab.ts";
import { approves, blueprints, regionOf, ofCloud } from "../src/pictures/pictures.ts";
import type { Resource } from "../src/pictures/resources.ts";
import type { Job } from "../src/pictures/workflows.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const JOBS = WORKFLOWS.flatMap(({ jobs }) => jobs);
const SITE = workflow("site.yml").jobs;
const of = (cloud: string, resources = RESOURCES) => ofCloud(cloud, resources);
const key = (one: Resource) => `${one.stack}/${one.type}.${one.name}`;
const said = (links: ReturnType<typeof linksOf>) => links.map((link) => `${link.from}>${link.to}:${link.kind}:${link.label}`);
/** The same resources, with one line of one block's code changed. */
const edit = (resources: Resource[], type: string, name: string | null, change: (body: string[], settings: string[]) => [string[], string[]]) =>
  resources.map((one) => (one.type === type && (name === null || one.name === name) ? (([body, settings]) => ({ ...one, body, settings }))(change(one.body, one.settings)) : one));

describe("A3, the blueprint of each cloud", () => {
  it("gives every resource of a cloud exactly one node, and stops at one that has no place", () => {
    for (const cloud of ["aws", "azure", "gcp"]) {
      const nodes = nodesOf(of(cloud));
      expect(nodes.flatMap((node) => node.resources).toSorted(), cloud).toEqual(of(cloud).map(key).toSorted());
    }
    // Counted by a person from the .tf files: every IAM block, the cost role's and the receiver's too, is identity (45 on AWS, the undo's three, the repair's two, the site's five and the arena's ten among them;
    // on Azure the bootstrap's 43, the undo's four and the site's eight among them, and the receiver's own identity and role assignment); each receiver has its own nodes, and so do
    // the arena's functions and tables, while its alarms, rules and stop stand with the receiver's.
    expect(nodesOf(of("aws")).map((node) => `${node.id}:${node.place}:${node.resources.length}`).toSorted()).toEqual(["alerts:monitoring:4", "arena-front:delivery:3", "arena-tables:data:4", "arena:compute:14", "cdn:delivery:4", "cost:cost:2", "edge:compute:2", "feed:data:1", "files:data:6", "identity:identity:45", "nothing-left:other:1", "other:other:1", "receiver:compute:5", "results:data:4", "schedule:monitoring:10", "state:state:7", "stop:monitoring:2", "watch:monitoring:10"]);
    expect(nodesOf(of("azure")).map((node) => `${node.id}:${node.resources.length}`).toSorted()).toEqual(["app:1", "cost:1", "feed:2", "identity:45", "nothing-left:1", "other:5", "receiver:6", "state:3", "stop:2", "vault:2", "watch:8"]);
    // Google's showcase apart, by the project that each block names (counted by a person from bootstrap/gcp/showcase.tf: in
    // showcase-live 5 roles, 9 grants, the receivers' accounts and GitHub's, and 3 grants on them; in showcase-site 1 grant,
    // site-deploy and GitHub's two grants on it). And the receiver's own stack, live-gcp/infra, all in showcase-live (counted from its
    // main.tf and stop.tf): Cloud Run, Firestore and its index, six alert policies beside the two channels, the workflow, the trigger.
    expect(nodesOf(of("gcp")).map((node) => `${node.id}:${node.place}:${node.resources.length}`).toSorted()).toEqual(["cost:cost:2", "identity:identity:17", "monitoring:monitoring:2", "nothing-left:other:2", "other:other:1", "showcase-live-alerts:monitoring:8", "showcase-live-budget:cost:1", "showcase-live-feed:data:2", "showcase-live-identity:identity:19", "showcase-live-receiver:compute:1", "showcase-live-secret:identity:2", "showcase-live-stop:monitoring:1", "showcase-live-topic:monitoring:2", "showcase-live-trigger:monitoring:1", "showcase-site-identity:identity:4", "state:state:2"]);
    const stranger: Resource = { stack: "site/infra/aws", type: "aws_lambda_function", name: "x", settings: [], many: null, parent: null, body: [] };
    expect(() => nodesOf([stranger])).toThrow(/no place in the blueprint/);
    // azapi by its service: one of no known service in the receiver's stack has no place either.
    expect(() => nodesOf([{ ...stranger, stack: "live/infra", type: "azapi_resource", service: "Microsoft.Compute/virtualMachines" }])).toThrow(/no place in the blueprint/);
  });

  it("puts the receiver's stack on Google in its own project, as its deploy and its provider say, and nothing of it elsewhere", () => {
    const read = (path: string) => readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
    expect(STACK_PROJECTS).toEqual({ "live-gcp/infra": "showcase-live", "site/deploy": "showcase-site" });
    // var.project_id there is the project that the deploy names GCP_LIVE_PROJECT_ID, which the bootstrap fills with showcase-live's.
    expect(read("live-gcp/deploy/deploy.py")).toMatch(/^ +"TF_VAR_project_id": env\["GCP_LIVE_PROJECT_ID"\],$/m);
    expect(read("bootstrap/gcp/showcase.tf")).toMatch(/live-gcp = \{ GCP_LIVE_PROJECT_ID = var\.live_project_id,/);
    expect(read("live-gcp/infra/versions.tf")).toMatch(/^provider "google" \{\n  project = var\.project_id\n/m);
    const live = RESOURCES.filter((one) => one.stack === "live-gcp/infra");
    expect(live.map((one) => projectOf(one))).toEqual(live.map(() => "showcase-live"));
    expect(nodesOf(live).every((node) => node.project === "showcase-live")).toBe(true);
    // Its lines may name no other project, and a type of it that has no place still stops the build.
    const run = live.find((one) => one.type === "google_cloud_run_v2_service")!;
    expect(() => projectOf({ ...run, body: [...run.body, "  project = var.bootstrap_project_id"] })).toThrow(/names a project other than its stack's/);
    expect(() => nodesOf([{ ...run, type: "google_compute_instance" }])).toThrow(/no place in the blueprint/);
    // The same variable in the bootstrap is still the bootstrap's own project.
    expect(projectOf({ ...run, stack: "bootstrap/gcp", body: ["  project = var.project_id"] })).toBeNull();
  });

  it("takes the site's own deploy for the run, never a receiver's", () => {
    const receiver = JOBS.find((one) => one.deploys && one.deployed === "live-gcp")!;
    expect(receiver.clouds).toEqual(["gcp"]);
    expect(said(linksOf("gcp", of("gcp"), [receiver, ...JOBS], approves))).toEqual(said(linksOf("gcp", of("gcp"), JOBS.filter((one) => one !== receiver), approves)));
    // Whatever deploys the site on Google, a link to the run's deploy says so from site.yml, never from the receiver's workflow.
    // No person approves the site's deploy, so the owner's line says nothing; with an approval, it would say so from the run.
    for (const link of linksOf("gcp", of("gcp"), JOBS, () => true).filter((one) => one.to === "deploy" || one.from === "deploy")) expect(link.evidence.join(" "), `${link.from}>${link.to}`).toMatch(/^site\.yml: release-gcp /);
  });

  it("draws Google's copy of the site, which no Terraform holds, as a box of Firebase Hosting in showcase-site, from deploy.py", () => {
    const made = MADE_BY_DEPLOY["gcp"]!;
    expect(made).toEqual([{ stack: "site/deploy", type: "google_firebase_hosting_site", name: "site", settings: ['site_id = "oplf-cloud-labs"'], many: null, parent: null, body: [] }]);
    expect(Object.keys(MADE_BY_DEPLOY)).toEqual(WITHOUT_STACK["site"]);
    expect(nodesOf(made)).toEqual([{ id: "showcase-site-hosting", place: "delivery", glyph: "cdn", product: "Firebase Hosting", project: "showcase-site", resources: ["site/deploy/google_firebase_hosting_site.site"] }]);
    // On the page, in both pictures, in the project of the site, and on no other cloud's.
    for (const lang of LANGS) {
      for (const one of blueprints(lang)) {
        const boxes = [one.plan, one.wide].map((plan) => plan.shapes.filter((shape) => shape.id === "showcase-site-hosting").length);
        expect(boxes, `${lang} ${one.cloud}`).toEqual(one.cloud === "gcp" ? [1, 1] : [0, 0]);
      }
    }
    // It says what makes it, never a count of blocks of code: there is none.
    for (const lang of LANGS) {
      const one = blueprints(lang).find((each) => each.cloud === "gcp")!;
      for (const plan of [one.plan, one.wide]) expect(plan.shapes.find((shape) => shape.id === "showcase-site-hosting")!.lines.map((line) => line.text).join(" "), lang).toBe(`Firebase Hosting ${WORDS[lang].how.map.byDeploy}`);
    }
    // deploy.py has to name its sites as the pictures read them, or the build stops.
    expect(() => madeByDeploy('GCP_SITES = ["oplf-cloud-labs"]')).toThrow(/GCP_SITES/);
    expect(madeByDeploy('GCP_SITES = ("a-b", "c")')["gcp"]![0]!.settings).toEqual(['site_id = "a-b"']);
  });

  it("puts a part where its owner goes, whatever the part's own name", () => {
    const role: Resource = { stack: "bootstrap/aws", type: "aws_iam_role", name: "cost", settings: [], many: null, parent: null, body: [] };
    const policy: Resource = { ...role, type: "aws_iam_role_policy", name: "reads", parent: "aws_iam_role.cost" };
    const lock: Resource = { stack: "bootstrap/azure", type: "azurerm_management_lock", name: "x", settings: [], many: null, parent: "azurerm_storage_account.state", body: [] };
    const account: Resource = { stack: "bootstrap/azure", type: "azurerm_storage_account", name: "state", settings: [], many: null, parent: null, body: [] };
    expect(nodesOf([role, policy]).map((node) => [node.id, node.resources.length])).toEqual([["identity", 2]]);
    // A lock would be "other" alone; as a part of the state's account it is state.
    expect(nodesOf([account, lock]).map((node) => [node.id, node.resources.length])).toEqual([["state", 2]]);
  });

  it("stops rather than put more links on one side than it has room for", () => {
    const words = { actor: { visitor: "V", github: "G", owner: "O" }, cloud: "C", account: "A", region: (x: string) => x, settingsIn: (x: string) => x, layer: { delivery: "D", compute: "C", data: "Da" }, platform: { identity: "I", state: "S", cost: "Co", monitoring: "M", other: "Ot" }, platformTitle: "P", showcase: (project: string) => project, approval: "a", count: (n: number) => String(n), byDeploy: "b" };
    const many = Array.from({ length: 6 }, () => ({ from: "visitor", to: "cdn", kind: "request" as const, label: null, evidence: [] }));
    expect(() => blueprint("aws", nodesOf(of("aws")), many, [], null, words)).toThrow(/more links on one side/);
    expect(() => blueprint("aws", nodesOf(of("aws")), many.slice(1), [], null, words)).not.toThrow();
    // The build stops where a link would cross a box, or a resource has no place: both are called where the pictures are made.
    expect(readFileSync(new URL("../src/pictures/blueprint.ts", import.meta.url), "utf8")).toContain("  if (crossed.length > 0) throw new Error(crossed[0]);");
    expect(readFileSync(new URL("../src/pictures/pictures.ts", import.meta.url), "utf8")).toContain("has not exactly one place for each resource");
  });

  it("says in the steps each label as the words have it", () => {
    for (const lang of LANGS) {
      const { label } = WORDS[lang].how.map;
      expect(blueprints(lang).find(({ cloud }) => cloud === "aws")!.steps.map((step) => step.label), lang).toEqual([label.tls, label.viewer, label.origin, label.oidc, null, label.uploads, label.state("AES256")]);
      expect(blueprints(lang).find(({ cloud }) => cloud === "azure")!.steps.map((step) => step.label), lang).toEqual([null, label.oidc, null, label.uploads, label.entra]);
    }
  });

  it("draws exactly these links today, each with the label that the code proves", () => {
    expect(said(linksOf("aws", of("aws"), JOBS, approves))).toEqual([
      "visitor>cdn:request:tls", "cdn>edge:request:viewer", "cdn>files:request:origin", "github>identity:control:oidc", "owner>deploy:control:null", "deploy>files:request:uploads", "deploy>state:request:state",
    ]);
    expect(said(linksOf("azure", of("azure"), JOBS, approves))).toEqual([
      "visitor>app:request:null", "github>identity:control:oidc", "owner>deploy:control:null", "deploy>app:request:uploads", "deploy>state:request:entra",
    ]);
    // On Google the site's run publishes through Firebase's own API: a deploy, and no state of Terraform.
    expect(said(linksOf("gcp", of("gcp"), JOBS, approves))).toEqual(["github>identity:control:oidc", "owner>deploy:control:null"]);
    for (const link of linksOf("aws", of("aws"), JOBS, approves)) expect(link.evidence.length > 0, `${link.from}>${link.to}`).toBe(link.label !== null);
  });

  it("reads each label's evidence from the right block, and from all of it", () => {
    const aws = of("aws");
    const label = (resources: Resource[], jobs: Job[] = JOBS) => Object.fromEntries(linksOf("aws", resources, jobs, approves).map((link) => [`${link.from}>${link.to}`, link.label]));
    // Another behaviour that lets plain HTTP in, or puts the function on another event, takes the label away.
    const other = (lines: string[]) => edit(aws, "aws_cloudfront_distribution", null, (body, s) => [[...body, "  ordered_cache_behavior {", ...lines, "  }"], s]);
    expect(label(other(['    viewer_protocol_policy = "allow-all"']))["visitor>cdn"]).toBeNull();
    expect(label(edit(aws, "aws_cloudfront_distribution", null, (body, s) => [body.map((line) => line.replace(/^(\s*)viewer_protocol_policy/, "$1origin_viewer_protocol_policy")), s]))["visitor>cdn"]).toBeNull();
    const moved = edit(aws, "aws_cloudfront_distribution", null, (body, s) => [body.map((line) => line.replace("default_cache_behavior {", "ordered_cache_behavior {")), s]);
    expect(label(moved)["cdn>edge"]).toBeNull();
    // A bucket policy that lets anyone read, or CloudFront without this distribution's ARN.
    const policy = (change: (line: string) => string) => edit(aws, "aws_s3_bucket_policy", "site", (body, s) => [body.map(change), s]);
    expect(label(policy((line) => line.replace('"aws:SourceArn" = aws_cloudfront_distribution.site.arn', '"aws:SourceAccount" = var.account_id')))["cdn>files"]).toBeNull();
    expect(label(policy((line) => line.replace(/Effect(\s*)= "Deny"/, 'Effect$1= "Allow"')))["cdn>files"]).toBeNull();
    expect(label(policy((line) => line.replace('Principal = { Service = "cloudfront.amazonaws.com" }', 'Principal = { AWS = var.reader }')))["cdn>files"]).toBeNull();
    // A statement more, for another principal, beside the two for CloudFront.
    const more = edit(aws, "aws_s3_bucket_policy", "site", (body, s) => [[...body, "      {", '        Effect    = "Allow"', "        Principal = { AWS = var.reader }", '        Action    = "s3:GetObject"', "      },"], s]);
    expect(label(more)["cdn>files"]).toBeNull();
    // No encryption declared for the state: no label.
    expect(label(aws.filter((one) => !(one.type === "aws_s3_bucket_server_side_encryption_configuration" && one.name === "state")))["deploy>state"]).toBeNull();
    // A job that reaches two clouds, with a secret named as a key, counts for both.
    for (const name of ["AZURE_CLIENT_SECRET", "AWS_SECRET_ACCESS_KEY", "AZURE_SP_JSON", "X_PASSWORD", "Y_TOKEN", "Z_CREDENTIALS"]) {
      const both = [...JOBS, { id: "both", needs: [], environment: null, secrets: [name], clouds: ["aws", "azure"], deploys: false, reads: [], condition: null }];
      expect(linksOf("azure", of("azure"), both, approves).find((link) => link.from === "github")!.label, name).toBeNull();
    }
    // Cloudflare's own tokens open the domain's zone and no cloud: a job that holds one and reaches AWS for the zone's state keeps the
    // sign-in keyless, and says so. Only the names that are said one by one: any other token, or a name like one, still counts.
    const zone = { id: "zone", needs: [], environment: null, secrets: ["AWS_STATE_BUCKET", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_LOOK_TOKEN"], clouds: ["aws"], deploys: false, reads: [], condition: null };
    const keyless = linksOf("aws", of("aws"), [...JOBS, zone], approves).find((link) => link.from === "github")!;
    expect(keyless.label).toBe("oidc");
    expect(keyless.evidence.join(" ")).toMatch(/except Cloudflare's own tokens, which reach no cloud$/);
    // dns.yml reaches AWS for the zone's state, so the site's own evidence says it there, and only there.
    expect(linksOf("aws", of("aws"), JOBS, approves).find((link) => link.from === "github")!.evidence.join(" ")).toMatch(/except Cloudflare's own tokens/);
    expect(linksOf("azure", of("azure"), JOBS, approves).find((link) => link.from === "github")!.evidence.join(" ")).not.toMatch(/Cloudflare/);
    for (const name of ["CLOUDFLARE_OTHER_TOKEN", "DNS_TOKEN", "IMPORT_APP_PRIVATE_KEY"]) {
      const other = { ...zone, secrets: [...zone.secrets, name] };
      expect(linksOf("aws", of("aws"), [...JOBS, other], approves).find((link) => link.from === "github")!.label, name).toBeNull();
    }
    // Azure: the oauth default on another account, or the state's blobs open to anyone, takes "Entra only" away.
    const azure = of("azure");
    const entra = (resources: Resource[]) => linksOf("azure", resources, JOBS, approves).find((link) => link.to === "state")!.label;
    const withoutDefault = edit(azure, "azurerm_storage_account", "state", (body, s) => [body.filter((line) => !line.includes("default_to_oauth_authentication")), s]);
    const logs: Resource = { stack: "bootstrap/azure", type: "azurerm_storage_account", name: "logs", settings: [], many: null, parent: null, body: ["  default_to_oauth_authentication = true"] };
    expect(entra([...withoutDefault, logs])).toBeNull();
    expect(entra(edit(azure, "azurerm_storage_account", "state", (body, s) => [body, s.map((one) => one.replace("allow_nested_items_to_be_public = false", "allow_nested_items_to_be_public = true"))]))).toBeNull();
  });

  it("drops a label as soon as its evidence is gone from the code", () => {
    const aws = of("aws");
    const label = (resources: Resource[], jobs: Job[] = JOBS, approve = approves) => Object.fromEntries(linksOf("aws", resources, jobs, approve).map((link) => [`${link.from}>${link.to}`, link.label]));
    expect(label(edit(aws, "aws_cloudfront_distribution", null, (body, s) => [body.map((line) => line.replace("redirect-to-https", "allow-all")), s]))["visitor>cdn"]).toBeNull();
    expect(label(edit(aws, "aws_cloudfront_distribution", null, (body, s) => [body.map((line) => line.replace("viewer-request", "viewer-response")), s]))["cdn>edge"]).toBeNull();
    expect(label(edit(aws, "aws_cloudfront_origin_access_control", null, (body, s) => [body, s.map((one) => one.replace('"always"', '"never"'))]))["cdn>files"]).toBeNull();
    expect(label(edit(aws, "aws_s3_bucket_public_access_block", "site", (body, s) => [body, s.filter((one) => !one.startsWith("block_public_policy"))]))["cdn>files"]).toBeNull();
    expect(label(edit(aws, "aws_s3_bucket_versioning", "state", (body, s) => [body, s.map((one) => one.replace("Enabled", "Suspended"))]))["deploy>state"]).toBeNull();
    // A secret that holds a key, in any job that reaches the cloud, and the sign-in is no longer keyless.
    const keyed = JOBS.map((job) => (job.id === "look-aws" ? { ...job, secrets: [...job.secrets, "AWS_SECRET_ACCESS_KEY"] } : job));
    expect(label(aws, keyed)["github>identity"]).toBeNull();
    expect(label(aws.filter((one) => one.type !== "aws_iam_openid_connect_provider"))["github>identity"]).toBeNull();
    expect(label(aws, JOBS, () => false)["owner>deploy"]).toBeNull();
    const azure = of("azure");
    const entra = (resources: Resource[]) => linksOf("azure", resources, JOBS, approves).find((link) => link.to === "state")!.label;
    expect(entra(edit(azure, "azurerm_storage_account", "state", (body, s) => [body, s.map((one) => one.replace("shared_access_key_enabled = false", "shared_access_key_enabled = true"))]))).toBeNull();
    expect(entra(edit(azure, "azurerm_storage_account", "state", (body, s) => [body.filter((line) => !line.includes("default_to_oauth_authentication")), s]))).toBeNull();
  });

  it("shows how changes arrive: the site's stages of each cloud, from site.yml", () => {
    expect(stagesOf("aws", SITE).map((job) => job.id)).toEqual(["build", "cleared-build", "look-aws", "deploy-aws"]);
    expect(stagesOf("azure", SITE).map((job) => job.id)).toEqual(["build", "cleared-build", "look-azure", "deploy-azure"]);
    // On Google, first to the preview channel, then to the live one: the run ends with the step that visitors get.
    expect(stagesOf("gcp", SITE).map((job) => job.id)).toEqual(["build", "cleared-build", "look-gcp", "deploy-gcp", "release-gcp"]);
    expect(finalDeploy("gcp", SITE)!.id).toBe("release-gcp");
    expect(["aws", "azure"].map((cloud) => finalDeploy(cloud, SITE)!.id)).toEqual(["deploy-aws", "deploy-azure"]);
    // No person approves a deploy of the site, so no stage says so.
    for (const lang of LANGS) for (const { cloud, plan, wide } of blueprints(lang)) for (const one of [plan, wide]) expect(one.shapes.filter((shape) => shape.kind === "stage").flatMap((shape) => shape.lines.map((line) => line.text)), `${lang} ${cloud}`).not.toContain(WORDS[lang].how.map.approval);
  });

  it("names the region where the code writes it, and none where it does not", () => {
    expect([regionOf("aws"), regionOf("azure"), regionOf("gcp")]).toEqual([{ where: "eu-west-2", kind: "region", layer: "data" }, { where: "centralus", kind: "settings", layer: "delivery" }, null]);
    // On its own lane, and on no other.
    for (const lang of LANGS) {
      const lanes = (cloud: string) => blueprints(lang).find((one) => one.cloud === cloud)!.plan.shapes.filter((shape) => shape.kind === "lane").map((shape) => shape.lines.map((line) => line.text).join(" "));
      const { map } = WORDS[lang].how;
      expect(lanes("aws").filter((text) => text.includes("eu-west-2")), lang).toEqual([`${map.layer.data} · ${map.region("eu-west-2")}`]);
      expect(lanes("azure").filter((text) => text.includes("centralus")), lang).toEqual([`${map.layer.delivery} · ${map.settingsIn("centralus")}`]);
    }
    // Two locations, and the site is in neither alone.
    const two = (["a", "b"] as const).map((name) => ({ stack: "site/infra/azure", type: "azapi_resource", name, settings: [`location = "${name === "a" ? "westeurope" : "centralus"}"`], many: null, parent: null, body: [] }));
    expect(regionOf("azure", {}, two)).toBeNull();
    expect(regionOf("aws", { "site/infra/aws/v.tf": 'provider "aws" {\n  region = var.region\n}\n' }, [])).toBeNull();
    // The receiver's data stands on the same lane: a region of its own takes the region off the lane.
    const receiver = Object.keys(STACK_FILES).find((path) => path.startsWith("live-aws/infra/") && /^provider "aws"/m.test(STACK_FILES[path]!));
    if (receiver) expect(regionOf("aws", { ...STACK_FILES, [receiver]: STACK_FILES[receiver]!.replace(/(provider "aws" \{\n\s*region\s*= )"eu-west-2"/, '$1"us-east-1"') })).toBeNull();
  });

  it("keeps every box inside 288 and no two boxes on top of each other, in every language", () => {
    for (const lang of LANGS) {
      for (const { cloud, plan, steps } of blueprints(lang)) {
        const boxes = plan.shapes.filter((shape) => ["node", "actor", "stage"].includes(shape.kind));
        for (const one of plan.shapes) expect(one.x >= 0 && one.x + one.w <= WIDTH && one.y >= 0 && one.y + one.h <= plan.height, `${lang} ${cloud} ${one.id}`).toBe(true);
        for (const a of boxes) for (const b of boxes) if (a !== b) expect(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y, `${a.id} ${b.id}`).toBe(true);
        expect(steps.map((step) => step.n), `${lang} ${cloud}`).toEqual(plan.links.map((link) => link.n));
        const { label } = WORDS[lang].how.map;
        for (const step of steps) if (step.label) expect([...Object.values(label).filter((one) => typeof one === "string"), label.state("AES256")], lang).toContain(step.label);
        expect(new Set(plan.shapes.filter((shape) => shape.kind === "stage").map((shape) => shape.id)).size, `${lang} ${cloud}`).toBe(plan.shapes.filter((shape) => shape.kind === "stage").length);
        // No two links run along the same stretch.
        const flat = plan.links.flatMap((link) => link.points.slice(1).map((p, i) => [link.n, link.points[i]!, p] as const)).filter(([, a, b]) => a[1] === b[1] && a[0] !== b[0]);
        for (const [n, a, b] of flat) for (const [m, c, d] of flat) if (n < m && a[1] === c[1]) expect(Math.max(a[0], b[0]) <= Math.min(c[0], d[0]) || Math.max(c[0], d[0]) <= Math.min(a[0], b[0]), `${lang} ${cloud} ${n} ${m}`).toBe(true);
        // The node's text says its resources, so no glyph or colour is the only sign.
        // Each node counts its blocks of code; one that deploy.py makes says so instead.
        for (const node of plan.shapes.filter((shape) => shape.kind === "node")) expect(node.lines.map((line) => line.text).join(" "), node.id).toContain(node.resources!.every((one) => one.startsWith("site/deploy/")) ? WORDS[lang].how.map.byDeploy : String(node.resources!.length));
      }
    }
  });

  it("stops rather than draw a link through a box", () => {
    const nodes = nodesOf(of("aws"));
    const words = { actor: { visitor: "V", github: "G", owner: "O" }, cloud: "C", account: "A", region: (x: string) => x, settingsIn: (x: string) => x, layer: { delivery: "D", compute: "C", data: "Da" }, platform: { identity: "I", state: "S", cost: "Co", monitoring: "M", other: "Ot" }, platformTitle: "P", showcase: (project: string) => project, approval: "a", count: (n: number) => String(n), byDeploy: "b" };
    expect(() => blueprint("aws", nodes, linksOf("aws", of("aws"), JOBS, approves), stagesOf("aws", SITE), null, words)).not.toThrow();
    expect(crossings(blueprint("aws", nodes, linksOf("aws", of("aws"), JOBS, approves), stagesOf("aws", SITE), null, words))).toEqual([]);
    // A line straight through a box between its two ends is found.
    const shape = (id: string, y: number) => ({ id, x: 40, y, w: 100, h: 30, kind: "node" as const, lines: [] });
    const plan = { width: WIDTH, height: 200, shapes: [shape("a", 0), shape("b", 60), shape("c", 120)], links: [{ n: 1, from: "a", to: "c", kind: "request" as const, points: [[90, 30], [90, 120]] as [number, number][], marker: [9, 9] as [number, number] }] };
    expect(crossings(plan)).toEqual(["link 1 from a to c crosses b"]);
    expect(crossings({ ...plan, shapes: [shape("a", 0), shape("c", 120)] })).toEqual([]);
    // An actor or a stage in the way counts as well, and so does a box that a line only just enters.
    expect(crossings({ ...plan, shapes: [shape("a", 0), { ...shape("b", 60), kind: "actor" as const }, shape("c", 120)] })).toEqual(["link 1 from a to c crosses b"]);
    expect(crossings({ ...plan, links: [{ ...plan.links[0]!, points: [[90, 30], [90, 63]] as [number, number][] }] })).toEqual(["link 1 from a to c crosses b"]);
    expect(crossings({ ...plan, links: [{ ...plan.links[0]!, points: [[20, 75], [60, 75]] as [number, number][] }] })).toEqual(["link 1 from a to c crosses b"]);
    const control = Array.from({ length: 3 }, () => ({ from: "github", to: "identity", kind: "control" as const, label: null, evidence: [] }));
    expect(() => blueprint("aws", nodes, control, [], null, words)).toThrow(/more links on one side/);
  });
});
