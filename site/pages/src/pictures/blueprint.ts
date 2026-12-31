// A3, the blueprint of each cloud: who comes from outside, how changes arrive, what serves the site in layers, and the
// platform under it, with numbered links. Everything is drawn from the code: each resource has its place by a rule here, and
// a link's label stands only where the setting that proves it is in the Terraform or the workflow; the steps below the
// picture quote it. Laid out from the data alone, 288 wide, so no text is drawn under 12 pixels.
import { WIDTH } from "./draw.ts";
import { breakLines } from "./map.ts";
import type { Resource } from "./resources.ts";
import { CLOUDFLARE, type Job } from "./workflows.ts";
import { iconPath, OFFICIAL, type IconName } from "./icons.ts";

export type Layer = "delivery" | "compute" | "data";
export type Platform = "identity" | "state" | "cost" | "monitoring" | "other";
export type Glyph = "cdn" | "function" | "bucket" | "app" | "key" | "database" | "coin" | "chart" | "box" | "person" | "pipeline";

/** Where each resource goes: the first rule that matches its stack, type and name. A resource that none matches stops the build. */
export const NODE_RULES: { stack: RegExp; type: RegExp; name?: RegExp; service?: RegExp; node: string; place: Layer | Platform; glyph: Glyph; product: string; icon?: IconName }[] = [
  // With the certificate of the copy's own name, which only the distribution uses.
  { stack: /^site\/infra\/aws$/, type: /^(?:aws_cloudfront_(?:distribution|origin_access_control)|aws_acm_certificate)$/, node: "cdn", place: "delivery", glyph: "cdn", product: "Amazon CloudFront", icon: "aws-cloudfront" },
  { stack: /^site\/infra\/aws$/, type: /^aws_cloudfront_function$/, node: "edge", place: "compute", glyph: "function", product: "CloudFront Functions", icon: "aws-cloudfront-functions" },
  { stack: /^site\/infra\/aws$/, type: /^aws_s3_bucket(?:_[a-z_]+)?$/, node: "files", place: "data", glyph: "bucket", product: "Amazon S3", icon: "aws-s3" },
  { stack: /^site\/infra\/azure$/, type: /^azapi_resource$/, node: "app", place: "delivery", glyph: "app", product: "Azure Static Web Apps", icon: "azure-static-web-apps" },
  // The receivers of the live feed (L1): each a stack of its own cloud. azapi by the service that its type names.
  { stack: /^live-aws\/infra$/, type: /^aws_lambda_(?:function|function_url|permission|alias)$/, node: "receiver", place: "compute", glyph: "function", product: "AWS Lambda", icon: "aws-lambda" },
  { stack: /^live-aws\/infra$/, type: /^aws_dynamodb_table$/, node: "feed", place: "data", glyph: "database", product: "Amazon DynamoDB", icon: "aws-dynamodb" },
  { stack: /^(?:live-aws|arena)\/infra$/, type: /^aws_cloudwatch_(?:log_group|metric_alarm)$/, node: "watch", place: "monitoring", glyph: "chart", product: "Amazon CloudWatch", icon: "aws-cloudwatch" },
  { stack: /^(?:live-aws|arena)\/infra$/, type: /^aws_cloudwatch_event_(?:rule|target)$/, node: "schedule", place: "monitoring", glyph: "pipeline", product: "Amazon EventBridge", icon: "aws-eventbridge" },
  { stack: /^(?:live-aws|arena)\/infra$/, type: /^aws_ssm_document$/, node: "stop", place: "monitoring", glyph: "box", product: "AWS Systems Manager", icon: "aws-systems-manager" },
  // The arena (arena/infra): a copy of the platform that visitors may take down, so its functions and tables are boxes of their own.
  { stack: /^arena\/infra$/, type: /^aws_lambda_(?:function|function_url|function_event_invoke_config|permission|alias)$/, node: "arena", place: "compute", glyph: "function", product: "AWS Lambda", icon: "aws-lambda" },
  { stack: /^arena\/infra$/, type: /^aws_dynamodb_table$/, node: "arena-tables", place: "data", glyph: "database", product: "Amazon DynamoDB", icon: "aws-dynamodb" },
  // The receiver on Google, in showcase-live: its alert policies join that project's channels (bootstrap/gcp) in one box.
  // The site's copy on Google: no Terraform holds it, deploy.py makes it (lab.ts, MADE_BY_DEPLOY), in showcase-site.
  { stack: /^site\/deploy$/, type: /^google_firebase_hosting_site$/, node: "hosting", place: "delivery", glyph: "cdn", product: "Firebase Hosting" },
  { stack: /^live-gcp\/infra$/, type: /^google_cloud_run_v2_service$/, node: "receiver", place: "compute", glyph: "function", product: "Cloud Run" },
  { stack: /^live-gcp\/infra$/, type: /^google_firestore_(?:database|index)$/, node: "feed", place: "data", glyph: "database", product: "Firestore" },
  { stack: /^live-gcp\/infra$/, type: /^google_monitoring_alert_policy$/, node: "alerts", place: "monitoring", glyph: "chart", product: "Cloud Monitoring" },
  { stack: /^live-gcp\/infra$/, type: /^google_workflows_workflow$/, node: "stop", place: "monitoring", glyph: "box", product: "Workflows" },
  { stack: /^live-gcp\/infra$/, type: /^google_eventarc_trigger$/, node: "trigger", place: "monitoring", glyph: "pipeline", product: "Eventarc" },
  { stack: /^bootstrap\/aws$/, type: /^aws_sns_topic(?:_policy)?$/, node: "alerts", place: "monitoring", glyph: "chart", product: "Amazon SNS", icon: "aws-sns" },
  { stack: /^bootstrap\/aws$/, type: /^aws_budgets_budget$/, node: "cost", place: "cost", glyph: "coin", product: "AWS Budgets", icon: "aws-budgets" },
  { stack: /^live\/infra$/, type: /^azapi_resource$/, service: /^Microsoft\.App\//, node: "receiver", place: "compute", glyph: "function", product: "Azure Container Apps" },
  { stack: /^live\/infra$/, type: /^azapi_resource$/, service: /^Microsoft\.DBforPostgreSQL\//, node: "feed", place: "data", glyph: "database", product: "Azure Database for PostgreSQL", icon: "azure-postgresql" },
  { stack: /^live\/infra$/, type: /^azapi_resource$/, service: /^Microsoft\.KeyVault\//, node: "vault", place: "identity", glyph: "key", product: "Azure Key Vault", icon: "azure-key-vault" },
  { stack: /^live\/infra$/, type: /^azapi_resource$/, service: /^Microsoft\.(?:ManagedIdentity|Authorization)\//, node: "identity", place: "identity", glyph: "key", product: "Entra ID" },
  { stack: /^live\/infra$/, type: /^azapi_resource$/, service: /^Microsoft\.(?:OperationalInsights|Insights)\//, node: "watch", place: "monitoring", glyph: "chart", product: "Azure Monitor", icon: "azure-monitor" },
  { stack: /^live\/infra$/, type: /^azapi_resource(?:_action)?$/, service: /^Microsoft\.Logic\//, node: "stop", place: "monitoring", glyph: "box", product: "Azure Logic Apps", icon: "azure-logic-apps" },
  { stack: /^bootstrap\/azure$/, type: /^azurerm_consumption_budget_resource_group$/, node: "cost", place: "cost", glyph: "coin", product: "Microsoft Cost Management", icon: "azure-cost-management" },
  // The arena's results, whose bucket the bootstrap makes so that no deploy can change its rules.
  { stack: /^bootstrap\/aws$/, type: /^aws_s3_bucket(?:_[a-z_]+)?$/, name: /^arena_results$/, node: "results", place: "data", glyph: "bucket", product: "Amazon S3", icon: "aws-s3" },
  { stack: /^bootstrap\/aws$/, type: /^aws_s3_bucket(?:_[a-z_]+)?$/, node: "state", place: "state", glyph: "database", product: "Amazon S3", icon: "aws-s3" },
  // The arena's public address, which the bootstrap makes so that no deploy can change it, and who may call the door.
  { stack: /^bootstrap\/aws$/, type: /^aws_cloudfront_(?:distribution|origin_access_control|function)$/, name: /^arena$/, node: "arena-front", place: "delivery", glyph: "cdn", product: "Amazon CloudFront", icon: "aws-cloudfront" },
  { stack: /^bootstrap\/aws$/, type: /^aws_lambda_permission$/, name: /^arena_door(?:_through)?$/, node: "arena", place: "compute", glyph: "function", product: "AWS Lambda", icon: "aws-lambda" },
  { stack: /^bootstrap\/aws$/, type: /^aws_iam_/, node: "identity", place: "identity", glyph: "key", product: "AWS IAM", icon: "aws-iam" },
  { stack: /^bootstrap\/azure$/, type: /^azurerm_storage_/, node: "state", place: "state", glyph: "database", product: "Azure Storage account", icon: "azure-storage-account" },
  { stack: /^bootstrap\/azure$/, type: /^azurerm_(?:role_definition|role_assignment|user_assigned_identity|federated_identity_credential)$/, node: "identity", place: "identity", glyph: "key", product: "Entra ID" },
  { stack: /^bootstrap\/gcp$/, type: /^google_storage_bucket/, node: "state", place: "state", glyph: "database", product: "Cloud Storage", icon: "gcp-cloud-storage" },
  { stack: /^bootstrap\/gcp$/, type: /^google_bigquery_dataset/, node: "cost", place: "cost", glyph: "coin", product: "BigQuery", icon: "gcp-bigquery" },
  { stack: /^bootstrap\/gcp$/, type: /^google_logging_log_view/, node: "monitoring", place: "monitoring", glyph: "chart", product: "Cloud Logging" },
  { stack: /^bootstrap\/gcp$/, type: /^google_(?:iam_workload_identity_pool|project_iam_custom_role|project_iam_member|service_account)/, node: "identity", place: "identity", glyph: "key", product: "IAM" },
  // The Google showcase's own: the receiver's secret, the topic that its stop listens to, where its alarms go, its budget.
  { stack: /^bootstrap\/gcp$/, type: /^google_secret_manager_secret(?:_iam_member)?$/, node: "secret", place: "identity", glyph: "key", product: "Secret Manager" },
  { stack: /^bootstrap\/gcp$/, type: /^google_pubsub_topic(?:_iam_member)?$/, node: "topic", place: "monitoring", glyph: "pipeline", product: "Pub/Sub" },
  { stack: /^bootstrap\/gcp$/, type: /^google_monitoring_notification_channel$/, node: "alerts", place: "monitoring", glyph: "chart", product: "Cloud Monitoring" },
  { stack: /^bootstrap\/gcp$/, type: /^google_billing_budget$/, node: "budget", place: "cost", glyph: "coin", product: "Cloud Billing" },
  { stack: /^bootstrap\//, type: /^(?:random_id|azurerm_resource_group|azurerm_management_lock)$/, node: "other", place: "other", glyph: "box", product: "" },
  // The stack that the night destroys (nothing-left): one empty thing per cloud, there by day only, and part of nothing that serves.
  { stack: /^nothing-left\/infra\/(?:aws|azure|gcp)$/, type: /^(?:aws_s3_bucket|azapi_resource|google_storage_bucket|random_id)$/, node: "nothing-left", place: "other", glyph: "box", product: "Destroyed by the night" },
];

export const LAYERS: Layer[] = ["delivery", "compute", "data"];
export const PLATFORM: Platform[] = ["identity", "state", "cost", "monitoring", "other"];

/** The projects of the Google showcase, apart from the bootstrap's and the stacks': each resource of bootstrap/gcp is in the
 * project that its lines name, by the variable or the data source of the project (its project, its account's path, its budget's
 * billing account). A project named any other way, or two, stop the build. */
export type Project = "showcase-site" | "showcase-live";
export const PROJECTS: Record<string, Project | null> = {
  "var.project_id": null,
  "var.bootstrap_project_id": null,
  "data.google_project.deploy": null,
  "var.site_project_id": "showcase-site",
  "var.live_project_id": "showcase-live",
  "data.google_project.live": "showcase-live",
};
/**
 * Stacks whose provider is in one project of the showcase: every resource there is in it, whatever its lines name. In live-gcp,
 * var.project_id is showcase-live: its deploy sets TF_VAR_project_id from GCP_LIVE_PROJECT_ID, which the bootstrap fills with
 * var.live_project_id. Its lines may name no other project.
 */
export const STACK_PROJECTS: Record<string, Project> = { "live-gcp/infra": "showcase-live", "site/deploy": "showcase-site" };
/** The project of a Google resource, by the projects that its lines name; none for a resource of another cloud. */
export function projectOf(one: Resource): Project | null {
  if (!one.type.startsWith("google_")) return null;
  const whole = STACK_PROJECTS[one.stack];
  if (whole) {
    const other = one.body.find((line) => [...line.matchAll(/\b(?:var\.[a-z_]*project[a-z_]*|data\.google_project\.[a-z_]+)\b/g)].some((hit) => hit[0] !== "var.project_id"));
    if (other !== undefined) throw new Error(`${one.stack}/${one.type}.${one.name} names a project other than its stack's`);
    return whole;
  }
  const named = one.body.flatMap((line) => [...line.matchAll(/\b(?:var\.[a-z_]*project[a-z_]*|data\.google_project\.[a-z_]+)\b/g)].map((hit) => hit[0]));
  const found = [...new Set(named.map((said) => {
    if (!(said in PROJECTS)) throw new Error(`${one.stack}/${one.type}.${one.name} names a project that the blueprint does not know: ${said}`);
    return PROJECTS[said]!;
  }))];
  if (found.length > 1) throw new Error(`${one.stack}/${one.type}.${one.name} names two projects`);
  return found[0] ?? null;
}

export interface Node {
  id: string;
  /** For Google: the showcase's project that it is in, apart from the others. */
  project?: Project;
  place: Layer | Platform;
  glyph: Glyph;
  /** The owner's icon for it, where a package has one. */
  icon?: IconName;
  product: string;
  /** The resources it stands for, stack/type.name. */
  resources: string[];
}

const key = (one: Resource) => `${one.stack}/${one.type}.${one.name}`;

/** One cloud's nodes, each with its resources. Every resource of the cloud is in exactly one. */
export function nodesOf(resources: Resource[]): Node[] {
  const nodes: Node[] = [];
  // The arena serves no visitor of the site, so its boxes come after those that do.
  for (const one of resources.toSorted((a, b) => Number(a.stack === "arena/infra") - Number(b.stack === "arena/infra"))) {
    // A part goes where its owner goes.
    const owner = one.parent ? resources.find((other) => other.stack === one.stack && `${other.type}.${other.name}` === one.parent)! : one;
    const rule = NODE_RULES.find((r) => r.stack.test(owner.stack) && r.type.test(owner.type) && (!r.name || r.name.test(owner.name)) && (!r.service || r.service.test(owner.service ?? "")));
    if (!rule) throw new Error(`${key(one)} has no place in the blueprint`);
    // A part is in its owner's project; a part that names one itself names the same.
    const project = projectOf(owner);
    if (one !== owner && one.type.startsWith("google_") && projectOf(one) !== null && projectOf(one) !== project) throw new Error(`${key(one)} is in another project than ${owner.type}.${owner.name}`);
    const id = project ? `${project}-${rule.node}` : rule.node;
    let node = nodes.find((n) => n.id === id);
    if (!node) nodes.push((node = { id, place: rule.place, glyph: rule.glyph, ...(rule.icon ? { icon: rule.icon } : {}), product: rule.product, ...(project ? { project } : {}), resources: [] }));
    else if (!node.product && rule.product) node.product = rule.product;
    node.resources.push(key(one));
  }
  // The site's files first of the stores: two links run to them across the lane before, over whatever boxes stand there.
  return nodes.toSorted((a, b) => Number(b.id === "files") - Number(a.id === "files"));
}

/** A link: from an outside actor, a stage or a node, to another. `evidence`: the lines of code that prove its label, or none. */
export interface Link {
  from: string;
  to: string;
  kind: "request" | "control";
  label: "tls" | "viewer" | "origin" | "oidc" | "approves" | "uploads" | "state" | "entra" | null;
  /** A value that the label names, as the code writes it: the state's encryption. */
  value?: string;
  evidence: string[];
}

/** The lines of a block, of one resource, or of every resource of a type. */
const bodyOf = (resources: Resource[], type: string, name: string | null) => resources.filter((one) => one.type === type && (name === null || one.name === name)).flatMap((one) => one.body);
/** The lines inside a nested block of a body, such as default_cache_behavior { … }, at any depth of its own. */
function inside(body: string[], block: string): string[] {
  const out: string[] = [];
  let depth = 0;
  for (const line of body) {
    if (depth === 0 && new RegExp(`^\\s*${block}\\s*\\{\\s*$`).test(line)) {
      depth = 1;
      continue;
    }
    if (depth > 0) {
      if (/\{\s*$/.test(line)) depth += 1;
      if (/^\s*\}/.test(line)) depth -= 1;
      if (depth > 0) out.push(line);
    }
  }
  return out;
}
const shown = (resources: Resource[], type: string, name: string | null, setting: string) => resources.some((one) => one.type === type && (name === null || one.name === name) && one.settings.includes(setting));
/** A secret whose name says it holds a key, a password, a token or credentials: what "no secret named as a key" rules out. */
export const STORED = /KEY|SECRET|PASSWORD|TOKEN|CREDENTIAL|JSON|PEM|CERT/i;
const TRUSTS = ["aws_iam_openid_connect_provider", "azurerm_federated_identity_credential", "google_iam_workload_identity_pool_provider"];

/**
 * The links of one cloud, each only where the code has what it needs, and its label only where the code proves it. `jobs`
 * are every job of every workflow; `approves` whether a person approves a job's environment, as github_checks.py holds GitHub to.
 */
export function linksOf(cloud: string, resources: Resource[], jobs: Job[], approves: (job: Job) => boolean): Link[] {
  const links: Link[] = [];
  const nodes = new Set(nodesOf(resources).map((n) => n.id));
  // The site's own deploy on this cloud: a receiver's deploy (live-gcp.yml and the like) is no stage of the site's run.
  const deploy = finalDeploy(cloud, jobs);
  // Every job that reaches this cloud, also one that would reach another as well.
  const reaching = jobs.filter((job) => job.clouds.includes(cloud));
  // Cloudflare's own tokens open the domain's zone and no cloud, so they are no key to this one; the evidence says when one is there.
  const elsewhere = (name: string) => CLOUDFLARE.includes(name.toUpperCase());
  const noKey = reaching.length > 0 && reaching.every((job) => !job.secrets.some((name) => STORED.test(name) && !elsewhere(name)));
  const besides = reaching.some((job) => job.secrets.some((name) => STORED.test(name) && elsewhere(name))) ? ", except Cloudflare's own tokens, which reach no cloud" : "";
  if (nodes.has("cdn")) {
    const distribution = bodyOf(resources, "aws_cloudfront_distribution", null);
    // Every behaviour, the default and any other, sends a visitor to HTTPS.
    const policies = distribution.map((line) => /^\s*viewer_protocol_policy\s*=\s*"([a-z-]+)"$/.exec(line)?.[1]).filter((one) => one !== undefined);
    const tls = policies.length > 0 && policies.every((one) => one === "redirect-to-https" || one === "https-only");
    links.push({ from: "visitor", to: "cdn", kind: "request", label: tls ? "tls" : null, evidence: tls ? [...new Set(policies)].map((one) => `aws_cloudfront_distribution: viewer_protocol_policy = "${one}"`) : [] });
    if (nodes.has("edge")) {
      // On the default behaviour, so on every visitor's request.
      const association = inside(inside(distribution, "default_cache_behavior"), "function_association");
      const viewer = association.some((line) => /^\s*event_type\s*=\s*"viewer-request"$/.test(line)) && association.some((line) => /^\s*function_arn\s*=\s*aws_cloudfront_function\.[a-z_]+\.arn$/.test(line));
      links.push({ from: "cdn", to: "edge", kind: "request", label: viewer ? "viewer" : null, evidence: viewer ? ['aws_cloudfront_distribution: default_cache_behavior { function_association { event_type = "viewer-request" } }'] : [] });
    }
    if (nodes.has("files")) {
      const site = resources.filter((r) => r.stack.startsWith("site/"));
      const policy = bodyOf(site, "aws_s3_bucket_policy", null);
      // Only CloudFront may read, and only for this distribution; a statement for everyone may only deny.
      const readers = policy.filter((line) => /Principal\s*=\s*\{\s*Service\s*=\s*"cloudfront\.amazonaws\.com"\s*\}/.test(line)).length;
      const scoped = policy.filter((line) => /"aws:SourceArn"\s*=\s*aws_cloudfront_distribution\.[a-z_]+\.arn/.test(line)).length;
      const everyone = policy.flatMap((line, i) => (/Principal\s*=\s*"\*"/.test(line) ? [policy.slice(Math.max(0, i - 4), i).reverse().find((one) => /Effect\s*=/.test(one)) ?? ""] : []));
      // Any other principal, such as an account or a role, might read too.
      const others = policy.filter((line) => /Principal\s*=/.test(line) && !/Principal\s*=\s*\{\s*Service\s*=\s*"cloudfront\.amazonaws\.com"\s*\}|Principal\s*=\s*"\*"/.test(line)).length;
      const origin = shown(resources, "aws_cloudfront_origin_access_control", null, 'signing_behavior = "always"') && distribution.some((line) => /^\s*origin_access_control_id\s*=\s*aws_cloudfront_origin_access_control\./.test(line))
        && readers > 0 && readers === scoped && others === 0 && everyone.every((one) => /"Deny"/.test(one))
        && ["block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"].every((one) => site.some((r) => r.type === "aws_s3_bucket_public_access_block" && r.settings.includes(`${one} = true`)));
      links.push({ from: "cdn", to: "files", kind: "request", label: origin ? "origin" : null, evidence: origin ? ['aws_cloudfront_origin_access_control: signing_behavior = "always"', 'aws_s3_bucket_policy: Principal = { Service = "cloudfront.amazonaws.com" }, "aws:SourceArn" = aws_cloudfront_distribution.site.arn', "aws_s3_bucket_public_access_block: block_public_acls, block_public_policy, ignore_public_acls, restrict_public_buckets = true"] : [] });
    }
  }
  if (nodes.has("app")) links.push({ from: "visitor", to: "app", kind: "request", label: null, evidence: [] });
  if (nodes.has("identity")) {
    const trust = resources.find((one) => TRUSTS.includes(one.type));
    const oidc = trust !== undefined && noKey;
    links.push({ from: "github", to: "identity", kind: "control", label: oidc ? "oidc" : null, evidence: oidc ? [trust!.type, `no job that reaches ${cloud} names a secret or variable like a key, a password, a token or credentials${besides}`] : [] });
  }
  if (deploy) {
    const approved = approves(deploy);
    links.push({ from: "owner", to: "deploy", kind: "control", label: approved ? "approves" : null, evidence: approved ? [`site.yml: ${deploy.id} runs in the environment ${deploy.environment}`, `github_checks.py: ENVIRONMENTS, ${deploy.environment} must have a required reviewer`] : [] });
    // A box of a project of the showcase stands apart, under the account, where no link runs: Google's Firebase Hosting has none.
    const target = nodes.has("files") ? "files" : nodes.has("app") ? "app" : null;
    if (target) links.push({ from: "deploy", to: target, kind: "request", label: "uploads", evidence: [`site.yml: ${deploy.id} runs deploy.py apply ${cloud}`] });
  }
  // Only a deploy that runs Terraform, for a stack of the site on this cloud, writes a state. On Google it publishes through
  // Firebase's own API, and keeps no state anywhere.
  if (deploy && nodes.has("state") && resources.some((one) => one.stack === `site/infra/${cloud}`)) {
    const algorithm = resources.find((one) => one.type === "aws_s3_bucket_server_side_encryption_configuration" && one.name === "state")?.settings.map((s) => /sse_algorithm = "([A-Za-z0-9:]+)"$/.exec(s)?.[1]).find(Boolean);
    const aws = shown(resources, "aws_s3_bucket_versioning", "state", 'versioning_configuration.status = "Enabled"') && algorithm !== undefined;
    // On the state's own account: no shared key, Entra by default, and nothing anonymous.
    const azure = shown(resources, "azurerm_storage_account", "state", "shared_access_key_enabled = false") && shown(resources, "azurerm_storage_account", "state", "allow_nested_items_to_be_public = false")
      && bodyOf(resources, "azurerm_storage_account", "state").some((line) => /^\s*default_to_oauth_authentication\s*=\s*true$/.test(line));
    const label = aws ? "state" : azure ? "entra" : null;
    const evidence = aws ? ['aws_s3_bucket_versioning.state: status = "Enabled"', `aws_s3_bucket_server_side_encryption_configuration.state: sse_algorithm = "${algorithm}"`] : azure ? ["azurerm_storage_account.state: shared_access_key_enabled = false", "azurerm_storage_account.state: default_to_oauth_authentication = true", "azurerm_storage_account.state: allow_nested_items_to_be_public = false"] : [];
    links.push({ from: "deploy", to: "state", kind: "request", label, ...(aws ? { value: algorithm! } : {}), evidence });
  }
  return links;
}

/** The site's deploy on a cloud that visitors get: the one that no other deploy of the site there waits for. On Google, the step
 * to the live channel, after the one to the preview channel. */
export function finalDeploy(cloud: string, jobs: Job[]): Job | undefined {
  const own = jobs.filter((job) => job.deploys && job.deployed === "site" && job.clouds.includes(cloud));
  return own.find((job) => !own.some((other) => other.needs.includes(job.id)));
}

/** The stages of the site's run for one cloud, from site.yml: what builds, what looks, what deploys, the last deploy last. */
export function stagesOf(cloud: string, jobs: Job[]): Job[] {
  const deploy = finalDeploy(cloud, jobs);
  if (!deploy) return [];
  const chain: Job[] = [];
  const walk = (job: Job) => {
    for (const need of job.needs) {
      const before = jobs.find((one) => one.id === need)!;
      // Of the jobs of no cloud, only those that come before every cloud are a stage, as the build is. One that waits for a
      // cloud's job only asks something in between.
      const early = before.clouds.length === 0 && before.needs.every((id) => jobs.find((one) => one.id === id)!.clouds.length === 0);
      if (early || before.clouds[0] === cloud) walk(before);
    }
    if (!chain.includes(job)) chain.push(job);
  };
  walk(deploy);
  return chain;
}

// Layout.
const PAD = 4;
const GAP = 6;
const LINE = 16;
const MONO = 7.8;
const SANS = 7.0;
/** The channels at each side, where the links run up and down beside the boxes: requests on the left, control on the right. */
const STEP = 4;
const LEFT = 5 * STEP + 6;
const RIGHT = 2 * STEP + 6;

export interface Shape {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  kind: "cloud" | "boundary" | "lane" | "node" | "actor" | "stage" | "platform";
  glyph?: Glyph;
  /** Where the owner's icon is served; drawn in place of the glyph. */
  icon?: string;
  lines: { text: string; style: "title" | "code" | "note" }[];
  /** For a node: its resources. */
  resources?: string[];
  dashed?: boolean;
}
export interface Drawn {
  n: number;
  from: string;
  to: string;
  kind: Link["kind"];
  points: [number, number][];
  marker: [number, number];
}
export interface Blueprint {
  width: number;
  height: number;
  shapes: Shape[];
  links: Drawn[];
}

export interface BlueprintWords {
  actor: { visitor: string; github: string; owner: string };
  cloud: string;
  account: string;
  region: (where: string) => string;
  settingsIn: (where: string) => string;
  layer: Record<Layer, string>;
  platform: Record<Platform, string>;
  platformTitle: string;
  /** The title of a project of the showcase. */
  showcase: (project: Project) => string;
  approval: string;
  count: (n: number) => string;
  /** For a node that no Terraform holds: what makes it instead. */
  byDeploy: string;
}

const fit = (text: string, width: number, char: number) => text.length * char + 12 <= width;

/** Where a cloud's site is, as its code writes it: a provider's region, where its data lives, or where a resource's settings are kept. */
export interface Region {
  where: string;
  kind: "region" | "settings";
  layer: Layer;
}

/** Whether deploy.py makes everything that a node stands for, through the cloud's own API, and no Terraform holds it. */
export const madeByDeploy = (node: Node) => node.resources.every((one) => one.startsWith("site/deploy/"));

/** The platform's nodes in the order of its parts. */
export const byPlatform = (nodes: Node[]) => nodes.filter((node) => (PLATFORM as string[]).includes(node.place)).toSorted((a, b) => PLATFORM.indexOf(a.place as Platform) - PLATFORM.indexOf(b.place as Platform));
/** The nodes of no project of the showcase. */
export const ownNodes = (nodes: Node[]) => nodes.filter((node) => !node.project);
/** The nodes of each layer that has any, in the order of the layers. */
export const byLayer = (nodes: Node[]): [Layer, Node[]][] => LAYERS.map((layer) => [layer, nodes.filter((node) => node.place === layer)] as [Layer, Node[]]).filter(([, here]) => here.length > 0);
/** Each project of the showcase that has nodes, in order, with its nodes: those of its layers in their order, then its platform. */
export function showcases(nodes: Node[]): [Project, Node[]][] {
  return (["showcase-site", "showcase-live"] as const).map((project) => {
    const here = nodes.filter((node) => node.project === project);
    return [project, [...byLayer(here).flatMap(([, list]) => list), ...byPlatform(here)]] as [Project, Node[]];
  }).filter(([, here]) => here.length > 0);
}

/** One cloud's blueprint. `region`: the region of its site's stack, on the layer it belongs to, where the code writes it. */
export function blueprint(cloud: string, nodes: Node[], links: Link[], stages: Job[], region: Region | null, words: BlueprintWords, official = OFFICIAL, approves: (job: Job) => boolean = (job) => job.deploys): Blueprint {
  const shapes: Shape[] = [];
  const left = PAD + LEFT;
  const right = WIDTH - PAD - RIGHT;
  const inner = right - left;
  let y = 0;
  const box = (id: string, x: number, w: number, kind: Shape["kind"], given: Shape["lines"], glyph?: Glyph, extra: Partial<Shape> = {}) => {
    const glyphRoom = glyph ? 24 : 0;
    // Each line wraps at spaces to the room it has; a word that is wider than the box stops the build.
    const lines = given.flatMap((line) => breakLines(line.text, Math.floor((w - glyphRoom - 12) / (line.style === "code" ? MONO : SANS)), false).map((text) => ({ text, style: line.style })));
    for (const line of lines) if (!fit(line.text, w - glyphRoom, line.style === "code" ? MONO : SANS)) throw new Error(`"${line.text}" does not fit its box`);
    const h = Math.max(lines.length * LINE + 12, glyph ? 32 : 0);
    const shape: Shape = { id, x, y, w, h, kind, lines, ...(glyph ? { glyph } : {}), ...extra };
    shapes.push(shape);
    return shape;
  };
  /** As many boxes in a row as the longest word allows, at most `most`; each row as tall as its tallest box. */
  const rows = (items: { id: string; lines: Shape["lines"]; glyph?: Glyph; extra?: Partial<Shape> }[], x0: number, width: number, kind: Shape["kind"], most: number) => {
    const longest = (glyph: boolean) => Math.max(...items.flatMap((item) => item.lines.flatMap((line) => line.text.split(" ").map((word) => word.length * (line.style === "code" ? MONO : SANS) + 12 + (glyph ? 24 : 0)))));
    let per = Math.min(most, items.length);
    while (per > 1 && (width - (per - 1) * GAP) / per < longest(items.some((item) => item.glyph))) per -= 1;
    const w = (width - (per - 1) * GAP) / per;
    for (let i = 0; i < items.length; i += per) {
      const top = y;
      let tallest = 0;
      items.slice(i, i + per).forEach((item, j) => {
        y = top;
        tallest = Math.max(tallest, box(item.id, x0 + j * (w + GAP), w, kind, item.lines, item.glyph, item.extra).h);
      });
      y = top + tallest + GAP;
    }
  };
  // Outside actors: who comes, who changes it, who approves.
  const actors = (["visitor", "github", "owner"] as const).filter((id) => links.some((link) => link.from === id));
  rows(actors.map((id) => ({ id, lines: [{ text: words.actor[id], style: "note" as const }] })), left, inner, "actor", 3);
  y += GAP;
  // The site's run for this cloud, as stages.
  if (stages.length > 0) {
    rows(stages.map((job, i) => ({ id: i === stages.length - 1 ? "deploy" : `stage-${job.id}`, lines: [{ text: job.id.replace(/-(?:aws|azure|gcp)$/, ""), style: "code" as const }, ...(job.deploys && approves(job) ? [{ text: words.approval, style: "note" as const }] : [])] })), left, inner, "stage", 3);
    y += GAP;
  }
  // The cloud, the account, the layers and the platform.
  const cloudTop = y;
  y += 6;
  const title = box("cloud-title", left, inner, "boundary", [{ text: words.cloud, style: "title" }]);
  shapes.splice(shapes.indexOf(title), 1);
  y += LINE + 4;
  const accountTop = y;
  y += 6;
  const account = box("account-title", left + GAP, inner - 2 * GAP, "boundary", [{ text: words.account, style: "note" }]);
  shapes.splice(shapes.indexOf(account), 1);
  y += LINE;
  const lane = (title: string, list: Node[], id = `lane-${title}`) => {
    const top = y;
    y += 4;
    const label = box(id, left + 2 * GAP, inner - 4 * GAP, "lane", [{ text: title, style: "note" }]);
    shapes.splice(shapes.indexOf(label), 1);
    // The title wraps as a box's words do. Room under it, where links run into the boxes without touching its letters.
    y += label.lines.length * LINE + 6;
    rows(list.map((node) => {
      const lines: Shape["lines"] = [];
      // A platform node says what it is for, then its product; a node of a layer, its product.
      if ((PLATFORM as string[]).includes(node.place)) lines.push({ text: words.platform[node.place as Platform], style: "title" });
      if (node.product) lines.push({ text: node.product, style: "note" });
      lines.push({ text: madeByDeploy(node) ? words.byDeploy : words.count(node.resources.length), style: "note" });
      return { id: node.id, lines, glyph: node.glyph, extra: { resources: node.resources, ...(official && node.icon ? { icon: iconPath(node.icon) } : {}) } };
    }), left + 3 * GAP, inner - 6 * GAP, "node", 2);
    shapes.push({ id, x: left + 2 * GAP, y: top, w: inner - 4 * GAP, h: y - top, kind: "lane", lines: label.lines, dashed: true });
    y += GAP;
  };
  const own = ownNodes(nodes);
  for (const layer of LAYERS) {
    const here = own.filter((node) => node.place === layer);
    if (here.length > 0) lane(region && region.layer === layer ? `${words.layer[layer]} · ${region.kind === "region" ? words.region(region.where) : words.settingsIn(region.where)}` : words.layer[layer], here);
  }
  const platform = byPlatform(own);
  if (platform.length > 0) lane(words.platformTitle, platform);
  shapes.push({ id: "account", x: left + GAP, y: accountTop, w: inner - 2 * GAP, h: y - accountTop, kind: "boundary", lines: [{ text: words.account, style: "note" }], dashed: true });
  y += GAP;
  // Each project of the showcase, apart, under the others: its own platform, and when it goes.
  for (const [project, here] of showcases(nodes)) {
    const top = y;
    y += 6;
    const title = box(`${project}-title`, left + GAP, inner - 2 * GAP, "boundary", [{ text: words.showcase(project), style: "note" }]);
    shapes.splice(shapes.indexOf(title), 1);
    y += title.lines.length * LINE;
    // Its layers, as the account's are drawn, then its platform.
    for (const [layer, list] of byLayer(here)) lane(words.layer[layer], list, `lane-${project}-${layer}`);
    const platform = byPlatform(here);
    if (platform.length > 0) lane(words.platformTitle, platform, `lane-${project}`);
    shapes.push({ id: project, x: left + GAP, y: top, w: inner - 2 * GAP, h: y - top, kind: "boundary", lines: title.lines, dashed: true });
    y += GAP;
  }
  shapes.push({ id: "cloud", x: left, y: cloudTop, w: inner, h: y - cloudTop, kind: "cloud", lines: [{ text: words.cloud, style: "title" }] });
  y += GAP;
  // The links, numbered, each in a channel of its own: requests on the left, control on the right. Each leaves its box from
  // below and enters the other from above, through the gaps between rows, so that it crosses no other box.
  const find = (id: string) => shapes.find((s) => s.id === id)!;
  const drawn: Drawn[] = [];
  const sides = { request: 0, control: 0 };
  links.forEach((link, i) => {
    const a = find(link.from);
    const b = find(link.to);
    const side = link.kind === "request" ? "left" : "right";
    const lane = sides[link.kind]++;
    if (lane >= (side === "left" ? 5 : 2)) throw new Error("more links on one side than it has room for");
    const x = side === "left" ? PAD + 3 + lane * STEP : WIDTH - PAD - 3 - lane * STEP;
    // Each link its own height in the gaps, so that two never run on top of each other.
    // Under the whole row that it leaves, so that it passes under a taller box beside its own.
    const below = Math.max(...shapes.filter((s) => s.y === a.y && s.kind === a.kind).map((s) => s.y + s.h)) + 2 + (i % 2);
    const above = b.y - 2 - (i % 2);
    const sx = a.x + a.w / 2 + (lane - 2) * 3;
    const tx = b.x + b.w / 2 + (lane - 2) * 3;
    drawn.push({ n: i + 1, from: link.from, to: link.to, kind: link.kind, points: [[sx, a.y + a.h], [sx, below], [x, below], [x, above], [tx, above], [tx, b.y]], marker: [Math.min(WIDTH - 9, Math.max(9, x)), (below + above) / 2] });
  });
  const plan = { width: WIDTH, height: y, shapes, links: drawn };
  const crossed = crossings(plan);
  if (crossed.length > 0) throw new Error(crossed[0]);
  return plan;
}

/** Every place where a link runs through a box other than its two ends. */
export function crossings(plan: Blueprint): string[] {
  const boxes = plan.shapes.filter((s) => !["cloud", "boundary", "lane"].includes(s.kind));
  const out: string[] = [];
  for (const link of plan.links) {
    for (let at = 1; at < link.points.length; at += 1) {
      const [[x1, y1], [x2, y2]] = [link.points[at - 1]!, link.points[at]!];
      for (const s of boxes) {
        if (s.id === link.from || s.id === link.to) continue;
        if (Math.max(x1, x2) > s.x + 1 && Math.min(x1, x2) < s.x + s.w - 1 && Math.max(y1, y2) > s.y + 1 && Math.min(y1, y2) < s.y + s.h - 1) out.push(`link ${link.n} from ${link.from} to ${link.to} crosses ${s.id}`);
      }
    }
  }
  return out;
}
