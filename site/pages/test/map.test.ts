import { createHash } from "node:crypto";
import { ELSEWHERE } from "../src/pictures/pictures.ts";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { WIDTH } from "../src/pictures/draw.ts";
import { BRANCH, NOT_YET, RESOURCES, STACK_FILES, TERRAFORM, TIERS, tiers } from "../src/pictures/lab.ts";
import { breakLines, mapSheet } from "../src/pictures/map.ts";
import { mapFiles, maps, nightOf, placedOnce } from "../src/pictures/pictures.ts";
import { kindOf, loadResources, readResources } from "../src/pictures/resources.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const key = (one: { stack: string; type: string; name: string }) => `${one.stack}/${one.type}.${one.name}`;
const words = { kind: { storage: "S", site: "W", app: "P", access: "A", watch: "M", other: "O" }, night: () => "n", trust: "T", tier: (tier: string) => tier };

describe("A3, what lives on each cloud", () => {
  it("reads every resource block of every stack, and nothing else", () => {
    // Counted another way: every line that opens a resource block, in every .tf file.
    const counted = Object.entries(STACK_FILES).flatMap(([path, text]) => [...text.matchAll(/^resource "([^"]+)" "([^"]+)"/gm)].map((hit) => `${path.slice(0, path.lastIndexOf("/"))}/${hit[1]}.${hit[2]}`));
    expect(RESOURCES.map(key).toSorted()).toEqual(counted.toSorted());
    expect(RESOURCES.length).toBe(280);
    // What no cloud's blueprint draws: the domain's zone on Cloudflare, all of it, and nothing else.
    expect(RESOURCES.filter((one) => ELSEWHERE.test(one.type)).map(key).toSorted()).toEqual(RESOURCES.filter((one) => one.stack === "dns/infra").map(key).toSorted());
    expect(RESOURCES.filter((one) => ELSEWHERE.test(one.type)).length).toBe(21);
    expect(RESOURCES.filter((one) => one.stack === "site/infra/aws").map((one) => `${one.type}.${one.name}`).toSorted()).toEqual([
      "aws_acm_certificate.front", "aws_acm_certificate.site", "aws_cloudfront_distribution.site", "aws_cloudfront_function.edge", "aws_cloudfront_function.headers", "aws_cloudfront_origin_access_control.site", "aws_s3_bucket.site", "aws_s3_bucket_lifecycle_configuration.site",
      "aws_s3_bucket_ownership_controls.site", "aws_s3_bucket_policy.site", "aws_s3_bucket_public_access_block.site", "aws_s3_bucket_versioning.site",
    ]);
  });

  it("leaves out the arena exactly as long as it makes nothing", () => {
    const { image } = JSON.parse(readFileSync(new URL("../../../arena/arena.json", import.meta.url), "utf8"));
    expect(NOT_YET).toEqual(image === null ? ["arena/infra"] : []);
    expect(Object.keys(STACK_FILES).some((path) => path.startsWith("arena/"))).toBe(image !== null);
  });

  it("says that the budgets the code declares are on the maps, where they are, and that none made by hand is", () => {
    const budgets = RESOURCES.filter((one) => one.type.includes("budget")).map(key).toSorted();
    expect(budgets).toEqual(["bootstrap/aws/aws_budgets_budget.arena", "bootstrap/aws/aws_budgets_budget.live_aws", "bootstrap/azure/azurerm_consumption_budget_resource_group.live", "bootstrap/gcp/google_billing_budget.live"]);
    const said = {
      en: "The budgets that this code declares are on these maps. A budget made by hand in a cloud's console is not.",
      es: "Los presupuestos que declara este código están en estos mapas. Un presupuesto creado a mano en la consola de una nube no lo está.",
      fr: "Les budgets que ce code déclare figurent sur ces cartes. Un budget créé à la main dans la console d'un cloud n'y figure pas.",
    };
    for (const lang of LANGS) {
      const listed = maps(lang).flatMap(({ rows }) => rows.map((row) => `${row[1]}/${row[0]}`));
      for (const budget of budgets) expect(listed, lang).toContain(budget);
      // As the page prints it: French gets its spaces that do not break.
      expect(WORDS[lang].how.map.money.replaceAll("\u00A0", " ").replaceAll("\u202F", " ").replaceAll("’", "'"), lang).toBe(said[lang]);
    }
  });

  it("gives every resource exactly one place on its cloud's map, and no place to anything else", () => {
    for (const lang of LANGS) {
      const all = maps(lang);
      expect(all.map(({ cloud }) => cloud), lang).toEqual(["aws", "azure", "gcp"]);
      const placed = all.flatMap(({ sheet }) => sheet.rects.flatMap((rect) => [rect.key, ...(rect.parts ?? [])]).filter(Boolean));
      expect(placed.toSorted(), lang).toEqual(RESOURCES.map(key).toSorted());
      // Each cloud's map holds only the stacks of that cloud.
      for (const { cloud, sheet } of all) for (const rect of sheet.rects.filter((one) => one.key)) expect(TERRAFORM.find((stack) => rect.key!.startsWith(`${stack.folder}/`))!.clouds, rect.key).toEqual([cloud]);
      // And its table says the same, a row for each resource.
      expect(all.flatMap(({ rows }) => rows.map((row) => `${row[1]}/${row[0]}`)).toSorted(), lang).toEqual(RESOURCES.map(key).toSorted());
      // The table says how often a block is made, its settings and what it is a part of.
      const row = (resource: string) => all.flatMap(({ rows }) => rows).find((one) => one[0] === resource && one[1]!.endsWith("/aws"))!;
      expect(row("aws_iam_role.ci")[3], lang).toBe("for_each = local.identities; max_session_duration = 3600");
      expect(row("aws_s3_bucket_versioning.site")[4], lang).toBe("aws_s3_bucket.site");
    }
  });

  it("puts the parts of a bucket, a storage account or a role inside it", () => {
    const parts = (parent: string) => RESOURCES.filter((one) => one.parent === parent && one.stack === "site/infra/aws").map((one) => one.type).toSorted();
    expect(parts("aws_s3_bucket.site")).toEqual(["aws_s3_bucket_lifecycle_configuration", "aws_s3_bucket_ownership_controls", "aws_s3_bucket_policy", "aws_s3_bucket_public_access_block", "aws_s3_bucket_versioning"]);
    expect(RESOURCES.find((one) => one.type === "aws_iam_role_policy" && one.name === "state")!.parent).toBe("aws_iam_role.ci");
    expect(RESOURCES.find((one) => one.type === "azurerm_storage_container")!.parent).toBe("azurerm_storage_account.state");
    expect(() => readResources({ "s/a.tf": 'resource "aws_s3_bucket_versioning" "x" {\n  bucket = aws_s3_bucket.gone.id\n}\n' })).toThrow(/not in its stack/);
  });

  it("shows the settings that the code writes as plain values, where they stand, and never a value from elsewhere", () => {
    const site = RESOURCES.filter((one) => one.stack === "site/infra/aws");
    expect(site.find((one) => one.type === "aws_s3_bucket_public_access_block")!.settings).toEqual(["block_public_acls = true", "block_public_policy = true", "ignore_public_acls = true", "restrict_public_buckets = true"]);
    expect(site.find((one) => one.type === "aws_s3_bucket_versioning")!.settings).toEqual(['versioning_configuration.status = "Enabled"']);
    expect(RESOURCES.find((one) => one.type === "google_storage_bucket")!.settings).toContain("versioning.enabled = true");
    expect(RESOURCES.find((one) => one.type === "azapi_resource" && one.stack === "site/infra/azure")!.settings).toEqual(['type = "Microsoft.Web/staticSites@2024-11-01"', 'location = "centralus"', 'sku.tier = "Free"']);
    const read = (body: string) => readResources({ "s/a.tf": `resource "aws_s3_bucket" "x" {\n${body}\n}\n` })[0]!.settings;
    expect(read('  bucket_prefix = "site-"')).toEqual(['bucket_prefix = "site-"']);
    for (const body of ['  bucket_prefix = "site-${var.account_id}"', "  bucket_prefix = var.prefix", '  bucket_prefix = local.x', '  # bucket_prefix = "site-"']) expect(read(body), body).toEqual([]);
    // Settings not on its type's list are not shown, even as plain values.
    expect(read('  force_destroy = true')).toEqual([]);
  });

  it("stops rather than show anything that looks like an id, and at a type that has no place", () => {
    for (const value of ['"site-123456789012"', '"0a1b2c3d-1234-4abc-8def-0123456789ab"', '"arn:aws:iam::111122223333:role/x"']) {
      expect(() => readResources({ "s/a.tf": `resource "aws_s3_bucket" "x" {\n  bucket_prefix = ${value}\n}\n` }), value).toThrow(/looks like an id/);
    }
    for (const value of ['"someone@example.com"', '"01ABCD-23EF45-6789AB"', '"arn:aws:s3:::name"', '"/subscriptions/x/y"']) {
      expect(() => readResources({ "s/a.tf": `resource "aws_s3_bucket" "x" {\n  bucket_prefix = ${value}\n}\n` }), value).toThrow(/looks like an id/);
    }
    // Not only settings: names, folders and for_each too.
    expect(() => readResources({ "s/a.tf": 'resource "aws_iam_role" "ci_123456789012" {\n}\n' })).toThrow(/name or for_each/);
    expect(() => readResources({ "s/a.tf": 'resource "aws_iam_role" "ci" {\n  for_each = toset(["x", "123456789012"])\n}\n' })).not.toThrow();
    const many = (line: string) => readResources({ "s/a.tf": `resource "aws_iam_role" "ci" {\n  ${line}\n}\n` })[0]!.many;
    expect([many('for_each = toset(["plan", "destroy"])'), many('for_each = toset(["x", "123456789012"])'), many('for_each = { prod = "123456789012" }'), many("for_each = {"), many("count = 2")]).toEqual(['for_each = toset(["plan", "destroy"])', "for_each = toset([ … ])", "for_each = { … }", "for_each = …", "count = 2"]);
    expect(() => readResources({ "s/a.tf": 'resource "aws_iam_role" "ci" {\n  count = 123456789012\n}\n' })).toThrow(/name or for_each/);
    // A setting counts only at its own place in the block: a type deeper in is not the resource's type.
    expect(readResources({ "s/a.tf": 'resource "azapi_resource" "x" {\n  type = "Microsoft.Web/staticSites@2024-11-01"\n  body = {\n    type = "secret-thing"\n  }\n}\n' })[0]!.settings).toEqual(['type = "Microsoft.Web/staticSites@2024-11-01"']);
    // azapi's place is by the service that its own type names: one not written out, or of no known service, stops the build.
    expect(() => readResources({ "s/a.tf": 'resource "azapi_resource" "x" {\n  type = var.kind\n}\n' })).toThrow(/whose service is not written out/);
    expect(() => readResources({ "s/a.tf": 'resource "azapi_resource" "x" {\n  type = "Microsoft.Compute/virtualMachines@2024-01-01"\n}\n' })).toThrow(/Microsoft.Compute\/virtualMachines\), which has no place/);
    expect(readResources({ "s/a.tf": 'resource "azapi_resource" "x" {\n  type = "Microsoft.App/containerApps@2024-03-01"\n}\n' })[0]!.service).toBe("Microsoft.App/containerApps");
    // A long run of spaces is read in linear time.
    const started = performance.now();
    readResources({ "s/a.tf": `resource "aws_s3_bucket" "x" {\n  bucket_prefix = ${" ".repeat(100_000)}x\n}\n` });
    expect(performance.now() - started).toBeLessThan(500);
    expect(() => readResources({ "s/a.tf": 'resource "oci_bucket" "x" {\n}\n' })).toThrow(/no place on the map/);
    expect(() => readResources({ "s/a.tf": 'resource "aws_s3_bucket" "x" {\n  bucket = "a"\n' })).toThrow(/without its end/);
    expect(() => readResources({ "s/a.tf": 'resource  aws_s3_bucket x {\n}\n' })).toThrow(/the block/);
    // Nothing on any map or in any table looks like an id.
    for (const lang of LANGS) {
      const said = maps(lang).flatMap(({ sheet, rows }) => [...sheet.lines.map((line) => line.text), ...rows.flat()]).join("\n");
      expect(said, lang).not.toMatch(/\d{9,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d|\/subscriptions\//i);
    }
    for (const one of RESOURCES) expect(kindOf(one.type, one.service), `${one.type} ${one.service ?? ""}`).toBeDefined();
  });

  it("keeps every line inside its box, and every box inside 288", () => {
    for (const lang of LANGS) {
      for (const { cloud, sheet } of maps(lang)) {
        for (const rect of sheet.rects) expect(rect.x >= 0 && rect.x + rect.w <= WIDTH && rect.y >= 0 && rect.y + rect.h <= sheet.height, `${lang} ${cloud}`).toBe(true);
        for (const line of sheet.lines) {
          // The innermost shape that the line starts in.
          const inside = sheet.rects.filter((rect) => line.x > rect.x && line.x < rect.x + rect.w && line.y > rect.y && line.y < rect.y + rect.h).toSorted((a, b) => a.w * a.h - b.w * b.h)[0];
          expect(inside, line.text).toBeDefined();
          const char = ["code", "setting", "part"].includes(line.style) ? 7.8 : 7.0;
          expect(line.x + line.text.length * char, `${lang} ${line.text}`).toBeLessThanOrEqual(inside!.x + inside!.w - 4);
        }
      }
    }
    for (const piece of breakLines("aws_s3_bucket_server_side_encryption_configuration.state", 20, true)) expect(piece.length).toBeLessThanOrEqual(20);
    expect(breakLines("aws_s3_bucket_server_side_encryption_configuration.state", 20, true).join("")).toBe("aws_s3_bucket_server_side_encryption_configuration.state");
    expect(breakLines("a_very_long_word_without_any_break_at_all", 10, false).every((one) => one.length <= 10)).toBe(true);
  });

  it("says what the night does with each stack, from stacks.json", () => {
    expect([nightOf("site/infra/aws"), nightOf("site/infra/azure"), nightOf("bootstrap/aws"), nightOf("site/infra/gcp"), nightOf("other/x")]).toEqual(["stays", "stays", "byHand", "unlisted", "unlisted"]);
    // The bootstrap is applied by hand with run.sh, and keeps its state outside the repo's own path, which the night judges.
    const read = (path: string) => readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
    expect(read("bootstrap/scripts/run.sh").length).toBeGreaterThan(0);
    expect(read("README.md")).toContain("The bootstrap itself is applied by hand, with `run.sh`.");
    for (const cloud of ["aws", "azure", "gcp"]) expect(read(`bootstrap/${cloud}/outputs.tf`), cloud).toMatch(/key\s*=\s*"bootstrap\/terraform\.tfstate"|prefix\s*=\s*"bootstrap"|container_name\s*=\s*"bootstrap"/);
    expect(nightOf("x/infra/aws", [{ name: "x", clouds: ["aws"], night: "destroyed" }])).toBe("destroyed");
    expect(() => nightOf("x/infra/aws", [{ name: "x", clouds: ["aws"], night: "sometimes" }])).toThrow(/cannot say/);
    for (const lang of LANGS) {
      const aws = maps(lang).find(({ cloud }) => cloud === "aws")!.sheet.lines.map((line) => line.text);
      const { map } = WORDS[lang].how;
      expect(aws.join(" "), lang).toContain(map.stays);
      expect(aws.join(" "), lang).toContain(map.byHand);
    }
  });

  it("shows on the map how often a block is made", () => {
    const aws = maps("en").find(({ cloud }) => cloud === "aws")!.sheet.lines.map((line) => line.text).join("").replace(/ /g, "");
    // As often as blocks have it: a part's for_each does not stand for its owner's.
    const withMany = RESOURCES.filter((r) => r.stack.endsWith("/aws") && r.many);
    for (const one of withMany) expect(aws.split(one.many!.replace(/ /g, "")).length - 1, `${one.type}.${one.name}`).toBe(withMany.filter((other) => other.many === one.many).length);
  });

  it("gives the receiver on Google's types the kinds of the other receivers, and no other type of theirs", () => {
    // As live-aws: the service an app, its table storage, its alarms and stop what watches it.
    const kinds = Object.fromEntries(RESOURCES.filter((one) => one.stack === "live-gcp/infra").map((one) => [one.type, kindOf(one.type)]));
    expect(kinds).toEqual({
      google_cloud_run_v2_service: "app",
      google_eventarc_trigger: "watch",
      google_firestore_database: "storage",
      google_firestore_index: "storage",
      google_monitoring_alert_policy: "watch",
      google_workflows_workflow: "watch",
    });
    for (const type of ["google_cloud_run_v2_job", "google_cloud_run_v2_service_iam_member", "google_firestore_document", "google_firestore_field", "google_workflows_workflow_iam_member", "google_eventarc_channel"]) expect(kindOf(type), type).toBeUndefined();
  });

  it("puts every part under the resource it belongs to", () => {
    // Read by a person from the .tf files on main 8bfb012, and those that PR 25 brings (bfe7791).
    const parts = RESOURCES.filter((one) => one.parent).map((one) => `${one.stack}/${one.type}.${one.name} < ${one.parent}`).toSorted();
    expect(parts).toEqual([
      "arena/infra/aws_cloudwatch_event_target.clock < aws_cloudwatch_event_rule.clock",
      "arena/infra/aws_cloudwatch_event_target.stop < aws_cloudwatch_event_rule.stop",
      "arena/infra/aws_cloudwatch_event_target.stop_failed < aws_cloudwatch_event_rule.stop_failed",
      "arena/infra/aws_lambda_alias.target < aws_lambda_function.target",
      "arena/infra/aws_lambda_function_event_invoke_config.once < aws_lambda_function.part",
      "arena/infra/aws_lambda_function_url.door < aws_lambda_function.part",
      "arena/infra/aws_lambda_function_url.target < aws_lambda_function.target",
      "arena/infra/aws_lambda_permission.clock < aws_lambda_function.part",
      "arena/infra/aws_lambda_permission.door_through_url < aws_lambda_function.part",
      "arena/infra/aws_lambda_permission.door_url < aws_lambda_function.part",
      "arena/infra/aws_lambda_permission.target_through_url < aws_lambda_function.target",
      "arena/infra/aws_lambda_permission.target_url < aws_lambda_function.target",
      "bootstrap/aws/aws_iam_role_policy.arena < aws_iam_role.arena",
      "bootstrap/aws/aws_iam_role_policy.arena_look < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy.arena_part < aws_iam_role.arena_part",
      "bootstrap/aws/aws_iam_role_policy.cost < aws_iam_role.cost",
      "bootstrap/aws/aws_iam_role_policy.dns < aws_iam_role.dns",
      "bootstrap/aws/aws_iam_role_policy.dns_look < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy.live_aws < aws_iam_role.live_aws",
      "bootstrap/aws/aws_iam_role_policy.live_aws_look < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy.live_receiver < aws_iam_role.live_receiver",
      "bootstrap/aws/aws_iam_role_policy.site < aws_iam_role.site",
      "bootstrap/aws/aws_iam_role_policy.state < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy.think < aws_iam_role.think",
      "bootstrap/aws/aws_iam_role_policy.undo < aws_iam_role.undo",
      "bootstrap/aws/aws_iam_role_policy_attachment.arena_apart < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy_attachment.arena_guardrails < aws_iam_role.arena",
      "bootstrap/aws/aws_iam_role_policy_attachment.arena_live_apart < aws_iam_role.arena",
      "bootstrap/aws/aws_iam_role_policy_attachment.ci < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy_attachment.dns_guardrails < aws_iam_role.dns",
      "bootstrap/aws/aws_iam_role_policy_attachment.live_aws_apart < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy_attachment.live_aws_guardrails < aws_iam_role.live_aws",
      "bootstrap/aws/aws_iam_role_policy_attachment.site_apart < aws_iam_role.ci",
      "bootstrap/aws/aws_iam_role_policy_attachment.site_arena_apart < aws_iam_role.site",
      "bootstrap/aws/aws_iam_role_policy_attachment.site_guardrails < aws_iam_role.site",
      "bootstrap/aws/aws_iam_role_policy_attachment.site_live_apart < aws_iam_role.site",
      "bootstrap/aws/aws_iam_role_policy_attachment.undo_guardrails < aws_iam_role.undo",
      "bootstrap/aws/aws_s3_bucket_lifecycle_configuration.state < aws_s3_bucket.state",
      "bootstrap/aws/aws_s3_bucket_ownership_controls.state < aws_s3_bucket.state",
      "bootstrap/aws/aws_s3_bucket_policy.arena_results < aws_s3_bucket.arena_results",
      "bootstrap/aws/aws_s3_bucket_policy.state < aws_s3_bucket.state",
      "bootstrap/aws/aws_s3_bucket_public_access_block.arena_results < aws_s3_bucket.arena_results",
      "bootstrap/aws/aws_s3_bucket_public_access_block.state < aws_s3_bucket.state",
      "bootstrap/aws/aws_s3_bucket_server_side_encryption_configuration.state < aws_s3_bucket.state",
      "bootstrap/aws/aws_s3_bucket_versioning.arena_results < aws_s3_bucket.arena_results",
      "bootstrap/aws/aws_s3_bucket_versioning.state < aws_s3_bucket.state",
      "bootstrap/aws/aws_sns_topic_policy.arena_mail < aws_sns_topic.arena_mail",
      "bootstrap/aws/aws_sns_topic_policy.live_aws_mail < aws_sns_topic.live_aws_mail",
      "bootstrap/azure/azurerm_federated_identity_credential.ci < azurerm_user_assigned_identity.ci",
      "bootstrap/azure/azurerm_federated_identity_credential.cost < azurerm_user_assigned_identity.cost",
      "bootstrap/azure/azurerm_federated_identity_credential.live < azurerm_user_assigned_identity.live",
      "bootstrap/azure/azurerm_federated_identity_credential.site < azurerm_user_assigned_identity.site",
      "bootstrap/azure/azurerm_federated_identity_credential.undo < azurerm_user_assigned_identity.undo",
      "bootstrap/azure/azurerm_management_lock.bootstrap < azurerm_resource_group.bootstrap",
      "bootstrap/azure/azurerm_storage_container.state < azurerm_storage_account.state",
      "bootstrap/azure/azurerm_storage_management_policy.state < azurerm_storage_account.state",
      "bootstrap/gcp/google_bigquery_dataset_iam_member.cost < google_bigquery_dataset.billing_export",
      "bootstrap/gcp/google_iam_workload_identity_pool_provider.github < google_iam_workload_identity_pool.github",
      "bootstrap/gcp/google_logging_log_view_iam_member.apply < google_logging_log_view.containers",
      "bootstrap/gcp/google_pubsub_topic_iam_member.monitoring < google_pubsub_topic.live_stop",
      "bootstrap/gcp/google_secret_manager_secret_iam_member.receiver < google_secret_manager_secret.live",
      "bootstrap/gcp/google_service_account_iam_member.live_uses < google_service_account.live",
      "bootstrap/gcp/google_storage_bucket_iam_policy.state < google_storage_bucket.state",
      "live-aws/infra/aws_cloudwatch_event_target.stop < aws_cloudwatch_event_rule.stop",
      "live-aws/infra/aws_cloudwatch_event_target.stop_failed < aws_cloudwatch_event_rule.stop_failed",
      "live-aws/infra/aws_lambda_alias.live < aws_lambda_function.live",
      "live-aws/infra/aws_lambda_function_url.alias < aws_lambda_function.live",
      "live-aws/infra/aws_lambda_permission.alias_through_url < aws_lambda_function.live",
      "live-aws/infra/aws_lambda_permission.alias_url < aws_lambda_function.live",
      "live-gcp/infra/google_firestore_index.newest < google_firestore_database.live",
      "site/infra/aws/aws_s3_bucket_lifecycle_configuration.site < aws_s3_bucket.site",
      "site/infra/aws/aws_s3_bucket_ownership_controls.site < aws_s3_bucket.site",
      "site/infra/aws/aws_s3_bucket_policy.site < aws_s3_bucket.site",
      "site/infra/aws/aws_s3_bucket_public_access_block.site < aws_s3_bucket.site",
      "site/infra/aws/aws_s3_bucket_versioning.site < aws_s3_bucket.site",
    ]);
    // And on which band each resource stands.
    const kinds = (stack: string) => Object.fromEntries(RESOURCES.filter((one) => one.stack === stack && !one.parent).map((one) => [`${one.type}.${one.name}`, kindOf(one.type, one.service)]));
    expect(kinds("site/infra/aws")).toEqual({ "aws_acm_certificate.front": "site", "aws_acm_certificate.site": "site", "aws_s3_bucket.site": "storage", "aws_cloudfront_origin_access_control.site": "site", "aws_cloudfront_function.edge": "site", "aws_cloudfront_function.headers": "site", "aws_cloudfront_distribution.site": "site" });
    expect(kinds("site/infra/azure")).toEqual({ "azapi_resource.site": "site" });
    expect(RESOURCES.find((one) => one.type === "aws_s3_bucket_server_side_encryption_configuration")!.settings).toEqual(['apply_server_side_encryption_by_default.sse_algorithm = "AES256"']);
  });

  it("reads around what Terraform does not read as code, and stops at what it cannot read", () => {
    const one = (text: string) => readResources({ "s/a.tf": text });
    // A heredoc's text is not code: a closing brace or a setting in it changes nothing.
    const heredoc = 'resource "aws_cloudfront_function" "edge" {\n  code = <<EOT\n  publish = false\n}\nEOT\n  publish = true\n}\n';
    expect(one(heredoc)[0]!.settings).toEqual(["publish = true"]);
    // A resource in a /* … */ comment is no resource.
    expect(one('/*\nresource "random_id" "x" {\n}\n*/\nresource "random_id" "y" {\n}\n').map((r) => r.name)).toEqual(["y"]);
    expect(() => one('  resource "random_id" "x" {\n  }\n')).toThrow(/left margin/);
    // A dynamic block, a key in capitals or a map keep the place of what follows them.
    const nested = 'resource "aws_cloudfront_distribution" "x" {\n  dynamic "origin" {\n    content {\n    }\n  }\n  Tags = {\n  }\n  default_cache_behavior {\n    viewer_protocol_policy = "redirect-to-https"\n  }\n  enabled = true\n}\n';
    expect(one(nested)[0]!.settings).toEqual(['default_cache_behavior.viewer_protocol_policy = "redirect-to-https"', "enabled = true"]);
    expect(one('resource "aws_iam_role" "x" {\n  for_each = toset([\n    "a",\n  ])\n}\n')[0]!.many).toBe("for_each = …");
    for (const value of ['"cl-a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6-"', '"cloud-labs-478213"']) expect(() => one(`resource "aws_s3_bucket" "x" {\n  bucket_prefix = ${value}\n}\n`), value).toThrow(/looks like an id/);
  });

  it("reads past comments as Terraform does, and stops the build where a block is hidden from either way of counting", () => {
    const aws = 'resource "aws_s3_bucket" "a" {\n}\n';
    // A line comment with /* or a quote in it hides nothing.
    for (const comment of ["# objects are under bootstrap/* and more", "// rewrites /docs/* to /docs/", '# a " quote']) {
      expect(readResources({ "s/a.tf": `${comment}\n${aws}resource "aws_s3_bucket" "b" {\n}\n` }).map((r) => r.name), comment).toEqual(["a", "b"]);
    }
    // A heredoc's marker in any case, and an indented end after <<-.
    const fn = (marker: string, end: string) => `resource "aws_cloudfront_function" "edge" {\n  code = <<${marker}\n  publish = false\n}\n${end}\n  publish = true\n}\n`;
    for (const [marker, end] of [["eot", "eot"], ["-EOT", "    EOT"], ["_x1", "_x1"]]) expect(readResources({ "s/a.tf": fn(marker!, end!) })[0]!.settings, marker).toEqual(["publish = true"]);
    // Counted another way at build time: a block that a comment or a heredoc hides stops it.
    expect(() => loadResources({ "s/a.tf": `/*\n${aws}*/\n` })).toThrow(/a comment or a heredoc may hide one/);
    expect(loadResources({ "s/a.tf": aws }).length).toBe(1);
    expect(readFileSync(new URL("../src/pictures/lab.ts", import.meta.url), "utf8")).toContain("export const RESOURCES: Resource[] = loadResources(STACK_FILES);");
    // Settings after an unnamed opening, or a closing with a bracket, keep their own place.
    const tagged = 'resource "aws_cloudfront_distribution" "x" {\n  default_cache_behavior {\n    headers = merge(local.h, {\n      a = 1\n    })\n    viewer_protocol_policy = "redirect-to-https"\n  }\n  enabled = true\n}\n';
    expect(readResources({ "s/a.tf": tagged })[0]!.settings).toEqual(['default_cache_behavior.viewer_protocol_policy = "redirect-to-https"', "enabled = true"]);
    // A long item in a for_each list is not shown.
    expect(readResources({ "s/a.tf": `resource "aws_iam_role" "x" {\n  for_each = toset(["${"a".repeat(40)}"])\n}\n` })[0]!.many).toBe("for_each = toset([ … ])");
    // Nor a stack folder or a tier that looks like an id.
    expect(() => readResources({ "s-123456789012/a.tf": aws })).toThrow(/looks like an id/);
    expect(() => tiers('ENVIRONMENTS = {"plan": ("plan", False)}', { "cloud-labs": { "owner@example.com": "x" } })).toThrow(/cannot show/);
  });

  it("stops the build when a resource has no box, as the page says", () => {
    expect(readFileSync(new URL("../src/pictures/pictures.ts", import.meta.url), "utf8")).toContain("    placedOnce(sheet, own, cloudName);");
    // What the night does with a stack that stacks.json says is destroyed.
    for (const lang of LANGS) {
      const said = maps(lang, RESOURCES, [{ name: "site", clouds: ["aws", "azure"], night: "destroyed" }]).find(({ cloud }) => cloud === "aws")!.sheet.lines.map((line) => line.text).join(" ");
      expect(said, lang).toContain(WORDS[lang].how.map.destroyed);
    }
    expect(() => maps("en")).not.toThrow();
    const own = RESOURCES.filter((one) => one.stack === "site/infra/aws");
    const sheet = mapSheet(own, ["site/infra/aws"], TIERS, words);
    expect(() => placedOnce(sheet, own, "AWS")).not.toThrow();
    const dropped = { ...sheet, rects: sheet.rects.filter((rect) => rect.key !== "site/infra/aws/aws_cloudfront_function.edge") };
    expect(() => placedOnce(dropped, own, "AWS")).toThrow(/not exactly one box/);
    const twice = { ...sheet, rects: [...sheet.rects, { x: 0, y: 0, w: 1, h: 1, kind: "box" as const, key: "site/infra/aws/aws_s3_bucket.site" }] };
    expect(() => placedOnce(twice, own, "AWS")).toThrow(/not exactly one box/);
    const invented = { ...sheet, rects: [...sheet.rects, { x: 0, y: 0, w: 1, h: 1, kind: "box" as const, key: "site/infra/aws/aws_s3_bucket.other" }] };
    expect(() => placedOnce(invented, own, "AWS")).toThrow(/not exactly one box/);
  });

  it("names who may sign in as the identities: each tier's GitHub environment, as the checks hold GitHub to", () => {
    expect(TIERS).toEqual([{ tier: "plan", environment: "plan", approved: false }, { tier: "apply", environment: "production", approved: true }, { tier: "destroy", environment: "nightly-destroy", approved: false }, { tier: "cost", environment: "cost", approved: false }]);
    expect(tiers('ENVIRONMENTS = {"plan": ("plan", False)}', {})).toEqual([{ tier: "plan", environment: "plan", approved: false }]);
    expect(BRANCH).toBe("main");
    for (const lang of LANGS) {
      const words = WORDS[lang].how.map;
      const said = maps(lang).find(({ cloud }) => cloud === "aws")!.sheet.lines.map((line) => line.text).join(" ");
      expect(said, lang).toContain(words.tier("apply", "production", true).split(" ").slice(-2).join(" "));
      expect(words.tier("apply", "production", true), lang).not.toBe(words.tier("apply", "production", false));
    }
    // In each bootstrap, and only there.
    const sheet = mapSheet(RESOURCES.filter((one) => one.stack === "site/infra/aws"), ["site/infra/aws"], TIERS, words);
    expect(sheet.rects.filter((rect) => rect.kind === "trust")).toEqual([]);
    for (const { cloud, sheet: own } of maps("en")) expect(own.rects.filter((rect) => rect.kind === "trust").length, cloud).toBe(1);
  });

  it("names the files it is drawn from with the start of their SHA-256", () => {
    for (const lang of LANGS) expect(mapFiles(lang).map(({ file }) => file), lang).toEqual(["stacks.json", "github_checks.py", "cost.json", WORDS[lang].how.run.joined(Object.keys(STACK_FILES).length)]);
    expect(mapFiles("en")[2]!.print).toBe(createHash("sha256").update(readFileSync(new URL("../../../bootstrap/cost.json", import.meta.url), "utf8")).digest("hex").slice(0, 12));
  });
});
