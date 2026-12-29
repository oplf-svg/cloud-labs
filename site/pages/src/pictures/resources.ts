// Reads the resource blocks of the Terraform stacks, for the map of what lives on each cloud: their type and name, where they
// belong, a few of their settings, and which resource each belongs to. Only literal values are shown: whatever comes from a
// variable, a secret or another resource is never read, so no account, subscription or project id can reach a page.

export interface Resource {
  /** The stack's folder, from the repo's root. */
  stack: string;
  type: string;
  name: string;
  /** The settings shown, as the code writes them: `attribute = literal`, in the order of the file. */
  settings: string[];
  /** for_each or count, as the code writes it, or null: then the block makes one resource. */
  many: string | null;
  /** The resource of the same stack that it belongs to (type.name), or null. */
  parent: string | null;
  /** Its lines as code, without comments: what the blueprint's links read their evidence from. Never shown as such. */
  body: string[];
  /** For azapi, which serves every service of Azure: the service, as its literal type names it, without the version. */
  service?: string;
}

export type Kind = "storage" | "site" | "app" | "access" | "watch" | "other";

/** Where each type belongs on the map. A type that is not here stops the build until it is given a place. */
export const KINDS: [RegExp, Kind][] = [
  [/^aws_s3_bucket(?:_[a-z_]+)?$/, "storage"],
  [/^azurerm_storage_(?:account|container|management_policy)$/, "storage"],
  [/^google_storage_bucket(?:_iam_policy)?$/, "storage"],
  [/^google_bigquery_dataset(?:_iam_member)?$/, "storage"],
  [/^aws_cloudfront_(?:distribution|function|origin_access_control)$/, "site"],
  // The certificate of the copy's own name (aws.oplf.dev), which CloudFront takes from ACM in us-east-1.
  [/^aws_acm_certificate$/, "site"],
  [/^aws_lambda_(?:function|function_url|function_event_invoke_config|permission|alias)$/, "app"],
  [/^aws_dynamodb_table$/, "storage"],
  [/^aws_(?:cloudwatch_(?:log_group|metric_alarm|event_rule|event_target)|ssm_document|sns_topic|sns_topic_policy)$/, "watch"],
  [/^aws_iam_(?:openid_connect_provider|role|role_policy|role_policy_attachment|policy)$/, "access"],
  [/^azurerm_(?:role_definition|role_assignment|user_assigned_identity|federated_identity_credential)$/, "access"],
  [/^google_(?:project_iam_custom_role|project_iam_member|iam_workload_identity_pool|iam_workload_identity_pool_provider|logging_log_view_iam_member)$/, "access"],
  // The Google showcase (bootstrap/gcp/showcase.tf): who the receiver runs as, its secret, and who may use either.
  [/^google_(?:service_account|service_account_iam_member|secret_manager_secret|secret_manager_secret_iam_member|pubsub_topic_iam_member)$/, "access"],
  // The showcase's alarms: where they mail, and the topic that the automatic stop listens to.
  [/^google_(?:monitoring_notification_channel|pubsub_topic)$/, "watch"],
  // The live feed's receiver on Google (live-gcp/infra): Cloud Run, its Firestore, and the alerts, workflow and trigger that stop it.
  [/^google_cloud_run_v2_service$/, "app"],
  [/^google_firestore_(?:database|index)$/, "storage"],
  [/^google_(?:monitoring_alert_policy|workflows_workflow|eventarc_trigger)$/, "watch"],
  // The domain's zone on Cloudflare (dns/infra): its DNSSEC and settings, and its records.
  [/^cloudflare_(?:zone_dnssec|zone_setting|universal_ssl_setting)$/, "access"],
  [/^cloudflare_dns_record$/, "site"],
  // The front door (dns/infra/front.tf): the rules at the apex, the Workers and their routes, and the load balancer once taken.
  [/^cloudflare_(?:ruleset|bot_management|workers_script_subdomain)$/, "access"],
  [/^cloudflare_(?:workers_route|load_balancer|load_balancer_pool)$/, "site"],
  [/^cloudflare_workers_script$/, "app"],
  [/^cloudflare_load_balancer_monitor$/, "watch"],
  [/^(?:random_id|azurerm_resource_group|azurerm_management_lock|google_logging_log_view|aws_budgets_budget|azurerm_consumption_budget_resource_group|google_billing_budget)$/, "other"],
];

/** azapi serves every service of Azure, so its place is by the service that its type names. One not here stops the build. */
export const SERVICES: [RegExp, Kind][] = [
  [/^Microsoft\.Web\/staticSites$/, "site"],
  [/^Microsoft\.App\/(?:containerApps|jobs|managedEnvironments)$/, "app"],
  [/^Microsoft\.DBforPostgreSQL\/flexibleServers(?:\/administrators)?$/, "storage"],
  [/^Microsoft\.(?:KeyVault\/vaults(?:\/secrets)?|ManagedIdentity\/userAssignedIdentities|Authorization\/roleAssignments)$/, "access"],
  // The night's stack to destroy (nothing-left/infra/azure): a group of network rules with no rule and no network.
  [/^Microsoft\.Network\/networkSecurityGroups$/, "access"],
  [/^Microsoft\.(?:OperationalInsights\/workspaces|Insights\/(?:diagnosticSettings|actionGroups|metricAlerts|activityLogAlerts)|Logic\/workflows(?:\/triggers)?)$/, "watch"],
];
const AZAPI = /^azapi_(?:resource|resource_action)$/;

/** The settings shown for each type, by their place in the block (block.attribute, or the attribute at the top), when their value
 * is a literal. Only these: a value somewhere else is never shown, even a plain one. */
export const SHOWN: Record<string, string[]> = {
  aws_s3_bucket: ["bucket_prefix"],
  aws_s3_bucket_public_access_block: ["block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"],
  aws_s3_bucket_ownership_controls: ["rule.object_ownership"],
  aws_s3_bucket_versioning: ["versioning_configuration.status"],
  aws_s3_bucket_server_side_encryption_configuration: ["apply_server_side_encryption_by_default.sse_algorithm", "rule.bucket_key_enabled"],
  aws_s3_bucket_lifecycle_configuration: ["noncurrent_version_expiration.noncurrent_days"],
  aws_cloudfront_distribution: ["enabled", "price_class", "http_version", "default_cache_behavior.viewer_protocol_policy", "viewer_certificate.minimum_protocol_version"],
  aws_cloudfront_origin_access_control: ["origin_access_control_origin_type", "signing_behavior", "signing_protocol"],
  aws_cloudfront_function: ["runtime", "publish"],
  aws_iam_role: ["path", "max_session_duration"],
  aws_iam_policy: ["path"],
  azurerm_storage_account: ["account_tier", "account_replication_type", "min_tls_version", "https_traffic_only_enabled", "allow_nested_items_to_be_public", "shared_access_key_enabled", "public_network_access_enabled", "blob_properties.versioning_enabled"],
  azurerm_storage_container: ["container_access_type"],
  azurerm_management_lock: ["lock_level"],
  azurerm_role_assignment: ["role_definition_name"],
  google_storage_bucket: ["uniform_bucket_level_access", "public_access_prevention", "versioning.enabled"],
  google_project_iam_custom_role: ["role_id"],
  google_bigquery_dataset: ["dataset_id"],
  google_monitoring_notification_channel: ["type"],
  google_firestore_database: ["type", "deletion_policy"],
  google_cloud_run_v2_service: ["invoker_iam_disabled", "template.timeout", "scaling.min_instance_count", "scaling.max_instance_count"],
  google_monitoring_alert_policy: ["combiner"],
  azapi_resource: ["type", "location", "sku.tier"],
  azapi_resource_action: ["type"],
  aws_lambda_function: ["runtime", "memory_size", "timeout"],
  aws_lambda_function_url: ["authorization_type"],
  aws_dynamodb_table: ["billing_mode"],
  aws_cloudwatch_log_group: ["retention_in_days"],
  random_id: ["byte_length"],
  cloudflare_zone_dnssec: ["status"],
  cloudflare_zone_setting: ["setting_id", "value"],
  cloudflare_universal_ssl_setting: ["enabled"],
  cloudflare_dns_record: ["type", "proxied", "ttl", "data.tag", "data.value"],
  cloudflare_ruleset: ["phase"],
  cloudflare_workers_script_subdomain: ["enabled", "previews_enabled"],
  cloudflare_workers_script: ["logpush"],
  cloudflare_load_balancer: ["steering_policy", "proxied"],
  cloudflare_load_balancer_monitor: ["type", "path", "interval"],
};

/** Which attribute names the resource that a block belongs to. A reference there to a block of the same stack makes it a part of it. */
export const PARENTS: [RegExp, string[]][] = [
  [/^aws_s3_bucket_[a-z_]+$/, ["bucket"]],
  [/^aws_iam_role_policy(?:_attachment)?$/, ["role"]],
  [/^azurerm_storage_(?:container|management_policy)$/, ["storage_account_id", "storage_account_name"]],
  [/^azurerm_federated_identity_credential$/, ["parent_id", "user_assigned_identity_id"]],
  [/^azurerm_management_lock$/, ["scope"]],
  [/^google_storage_bucket_iam_policy$/, ["bucket"]],
  [/^google_iam_workload_identity_pool_provider$/, ["workload_identity_pool_id"]],
  [/^google_bigquery_dataset_iam_member$/, ["dataset_id"]],
  [/^google_service_account_iam_member$/, ["service_account_id"]],
  [/^google_secret_manager_secret_iam_member$/, ["secret_id"]],
  [/^google_pubsub_topic_iam_member$/, ["topic"]],
  [/^google_firestore_index$/, ["database"]],
  [/^aws_lambda_(?:function_url|function_event_invoke_config|permission|alias)$/, ["function_name"]],
  [/^aws_cloudwatch_event_target$/, ["rule"]],
  [/^aws_sns_topic_policy$/, ["arn"]],
];

export const kindOf = (type: string, service?: string): Kind | undefined =>
  AZAPI.test(type) ? SERVICES.find(([pattern]) => pattern.test(service ?? ""))?.[1] : KINDS.find(([pattern]) => pattern.test(type))?.[1];

/** A literal: true, false, a number, or a string with no ${…} in it. Nothing that looks like an id, even then. */
const LITERAL = /^(?:true|false|-?\d+(?:\.\d+)?|"[^"$\\]*")$/;
/** What looks like an id: long numbers, GUIDs, billing accounts, ARNs, addresses of mail, and Azure's paths. */
export const ID = /\d{9,}|\b[0-9a-f]{32}\b|-\d{6,8}\b|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\b[0-9a-f]{6}-[0-9a-f]{6}-[0-9a-f]{6}\b|\barn:|[^\s@"]+@[^\s@"]+\.[a-z]{2,}|\/subscriptions\//i;
/** A collection written into for_each, shown only if each item is a short plain word. */
const PLAIN = /^"[a-z][a-z0-9_-]{0,30}"$/;

function fail(stack: string, what: string): never {
  throw new Error(`${stack}: ${what}, which the map cannot read`);
}

// A file without what Terraform never reads as code: block comments and the text of heredocs, each kept as empty lines.
export function plain(text: string): string {
  const out: string[] = [];
  let comment = false;
  let heredoc: string | null = null;
  for (const line of text.split("\n")) {
    if (heredoc !== null) {
      if (line.trim() === heredoc) heredoc = null;
      out.push("");
      continue;
    }
    // Character by character, so that /* inside a string, such as "arn:…:policy/*", is not taken for a comment.
    let kept = "";
    let quoted = false;
    for (let at = 0; at < line.length; at += 1) {
      const pair = line.slice(at, at + 2);
      if (comment) {
        if (pair === "*/") {
          comment = false;
          at += 1;
        }
        continue;
      }
      if (!quoted && pair === "/*") {
        comment = true;
        at += 1;
        continue;
      }
      // A line comment ends the line's code: a /* or a quote in it means nothing.
      if (!quoted && (line[at] === "#" || pair === "//")) break;
      if (line[at] === '"' && line[at - 1] !== "\\") quoted = !quoted;
      kept += line[at];
    }
    // Terraform takes any identifier as a heredoc's marker, in any case.
    const opens = /<<-?([A-Za-z_][A-Za-z0-9_]*)\s*$/.exec(kept);
    if (opens) heredoc = opens[1]!;
    out.push(kept);
  }
  return out.join("\n");
}

/** The blocks of a file: each line that opens one at the left margin, and its body up to the brace that closes it. */
function blocks(stack: string, file: string, text: string): { keyword: string; type: string; name: string; body: string[] }[] {
  const lines = plain(text).split("\n");
  // terraform fmt writes every block at the left margin; one written deeper in would be missed, so it stops the build.
  if (lines.some((line) => /^\s+(?:resource|data|ephemeral)\s+"/.test(line))) fail(stack, `a block that does not start at the left margin in ${file}`);
  const out: { keyword: string; type: string; name: string; body: string[] }[] = [];
  let i = 0;
  while (i < lines.length) {
    const empty = /^(resource|data|ephemeral)\s+"([^"]+)"\s+"([^"]+)"\s*\{\s*\}\s*$/.exec(lines[i]!);
    if (empty) {
      out.push({ keyword: empty[1]!, type: empty[2]!, name: empty[3]!, body: [] });
      i += 1;
      continue;
    }
    const head = /^(resource|data|ephemeral)\s+"([^"]+)"\s+"([^"]+)"\s*\{\s*$/.exec(lines[i]!);
    if (/^(?:resource|data|ephemeral)\b/.test(lines[i]!) && !head) fail(stack, `the block "${lines[i]}" in ${file}`);
    if (!head) {
      i += 1;
      continue;
    }
    // The body ends at the first line that is only a closing brace at the left margin: terraform fmt writes every block so.
    let end = i + 1;
    while (end < lines.length && lines[end] !== "}") end += 1;
    if (end >= lines.length) end = -1;
    if (end < 0) fail(stack, `a block without its end in ${file}`);
    const body = lines.slice(i + 1, end);
    if (body.some((line) => /^(?:resource|data|ephemeral|module|locals|output|variable)\b/.test(line))) fail(stack, `a block inside another in ${file}`);
    out.push({ keyword: head[1]!, type: head[2]!, name: head[3]!, body });
    i = end + 1;
  }
  return out;
}

/** Resource blocks counted another way: lines that open one, after only full-line comments are left out. Where this and the
 * reader disagree, something hides a block from one of them, and the build stops. */
export function crossCount(files: Record<string, string>, resources: Resource[]): void {
  const counted = Object.entries(files).flatMap(([path, text]) => text.split("\n").filter((line) => /^resource\s+"/.test(line)).map(() => path.slice(0, path.lastIndexOf("/"))));
  if (counted.length !== resources.length) throw new Error(`the stacks: ${counted.length} resource blocks by their first lines, ${resources.length} read; a comment or a heredoc may hide one, which the map cannot read`);
}

/** The resources of every stack, read and counted another way; the build stops where the two disagree. */
export function loadResources(files: Record<string, string>): Resource[] {
  const read = readResources(files);
  crossCount(files, read);
  return read;
}

/** The resources of every stack, from its .tf files by their paths from the repo's root. Data sources are not resources: they only read. */
export function readResources(files: Record<string, string>): Resource[] {
  const all: Resource[] = [];
  for (const [path, text] of Object.entries(files).toSorted(([a], [b]) => (a < b ? -1 : 1))) {
    const stack = path.slice(0, path.lastIndexOf("/"));
    for (const { keyword, type, name, body } of blocks(stack, path, text)) {
      if (keyword !== "resource") continue;
      const code = body.filter((line) => !/^\s*(?:#|\/\/)/.test(line));
      // azapi's service, from its own literal type at the top of the block, as Microsoft.Service/kind@version.
      const service = AZAPI.test(type) ? /^ {2}type\s*=\s*"([A-Za-z]+\.[A-Za-z]+(?:\/[A-Za-z]+)+)@[0-9a-z-]+"\s*$/.exec(code.find((line) => /^ {2}type\s*=/.test(line)) ?? "")?.[1] : undefined;
      if (AZAPI.test(type) && !service) fail(stack, `${type}.${name}, whose service is not written out`);
      if (!kindOf(type, service)) fail(stack, `the type ${type}${service ? ` (${service})` : ""}, which has no place on the map`);
      const settings: string[] = [];
      // The block that a line stands in, so that a setting says where it is: versioning.enabled, not only enabled.
      const inside: string[] = [];
      for (const line of code) {
        // Any line that opens a block or a map, also dynamic "x" { or a key in capitals, and any line that closes one.
        const opens = /^\s*(?:dynamic\s+"([A-Za-z0-9_]+)"|"?([A-Za-z0-9_]+)"?)\s*(?:=\s*)?\{\s*$/.exec(line);
        if (opens) {
          inside.push(opens[1] ?? opens[2]!);
          continue;
        }
        if (/\{\s*$/.test(line)) {
          inside.push("?");
          continue;
        }
        if (/^\s*\}[\s,)\]]*$/.test(line)) {
          inside.pop();
          continue;
        }
        // Trimmed first, so that no pattern has to find the end of a long run of spaces.
        const hit = /^([a-z_]+)\s*=\s*(.*)$/.exec(line.trim());
        if (!hit) continue;
        const place = [inside.at(-1), hit[1]].filter(Boolean).join(".");
        if (!(SHOWN[type] ?? []).includes(place) || !LITERAL.test(hit[2]!)) continue;
        if (ID.test(hit[2]!)) fail(stack, `a value of ${type}.${name} that looks like an id`);
        settings.push(`${place} = ${hit[2]}`);
      }
      let written = code.map((line) => /^ {2}((?:for_each|count)\s*=\s*.*)$/.exec(line.trimEnd())?.[1]).find((one) => one !== undefined) ?? null;
      // Written over several lines: only its start is on this one, so the rest is not said.
      if (written !== null && [..."([{"].some((open, i) => written!.split(open).length !== written!.split(")]}"[i]!).length)) written = written.replace(/=\s*.*$/, "= …");
      // A collection written into the line is shown only if its items are short plain words; a map's values never.
      const many = written === null ? null : written.replace(/\{[^}]*\}?\s*$/, "{ … }").replace(/\[([^\]]*)\]/g, (list, items: string) => (items.split(",").map((one) => one.trim()).filter(Boolean).every((one) => PLAIN.test(one)) ? list : "[ … ]"));
      for (const said of [type, name, stack, many ?? ""]) if (ID.test(said)) fail(stack, `the name or for_each of ${type}.${name}, which looks like an id`);
      all.push({ stack, type, name, settings, many, parent: null, body: code, ...(service ? { service } : {}) });
      const attributes = PARENTS.find(([pattern]) => pattern.test(type))?.[1] ?? [];
      const said = code.map((line) => /^ {2}([a-z_]+)\s*=\s*(.+)$/.exec(line)).filter((hit) => hit && attributes.includes(hit[1]!));
      const reference = said.map((hit) => /\b((?:aws|azurerm|azapi|google|random)_[a-z0-9_]+\.[a-z0-9_]+)\b/.exec(hit![2]!)?.[1]).find(Boolean);
      // A block made once for each of another block's resources belongs to it as well.
      const over = written ? /=\s*((?:aws|azurerm|azapi|google)_[a-z0-9_]+\.[a-z0-9_]+)\s*$/.exec(written)?.[1] : undefined;
      all.at(-1)!.parent = reference ?? over ?? null;
    }
  }
  // A part has to belong to a block of its own stack, or it stands alone, which a test then says.
  for (const one of all) {
    if (one.parent && !all.some((other) => other.stack === one.stack && `${other.type}.${other.name}` === one.parent)) fail(one.stack, `${one.type}.${one.name} belongs to ${one.parent}, which is not in its stack`);
  }
  const keys = all.map((one) => `${one.stack}/${one.type}.${one.name}`);
  if (new Set(keys).size !== keys.length) fail("the stacks", "a resource twice");
  return all;
}
