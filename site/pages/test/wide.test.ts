import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { blueprint, byPlatform, LAYERS, linksOf, nodesOf, ownNodes, PLATFORM, projectOf, showcases, stagesOf, type Shape } from "../src/pictures/blueprint.ts";
import { RESOURCES, TERRAFORM, WORKFLOWS, workflow } from "../src/pictures/lab.ts";
import { approves, blueprints, showcaseUntil } from "../src/pictures/pictures.ts";
import type { Resource } from "../src/pictures/resources.ts";
import { day } from "../src/text/paths.ts";
import { lineCrossings, WIDE_WIDTH, wideBlueprint } from "../src/pictures/wide.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const JOBS = WORKFLOWS.flatMap(({ jobs }) => jobs);
const SITE = workflow("site.yml").jobs;
const of = (cloud: string) => RESOURCES.filter((one) => TERRAFORM.find((stack) => stack.folder === one.stack)!.clouds[0] === cloud);
const W = { actor: { visitor: "Visitor", github: "GitHub Actions", owner: "Required reviewer" }, cloud: "C", account: "A", region: (x: string) => x, settingsIn: (x: string) => x, layer: { delivery: "D", compute: "Co", data: "Da" }, platform: { identity: "I", state: "S", cost: "Ct", monitoring: "M", other: "O" }, platformTitle: "P", showcase: (project: string) => project, approval: "a", count: (n: number) => String(n), byDeploy: "b" };
const ALL = LANGS.flatMap((lang) => blueprints(lang).map((one) => ({ lang, ...one })));
const BOXES = ["node", "actor", "stage"];
const apart = (a: Shape, b: Shape) => a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y;
const inside = (a: Shape, b: Shape) => a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;
const words = (shapes: Shape[]) => shapes.flatMap((one) => one.lines.flatMap((line) => line.text.split(/\s+/))).filter(Boolean).toSorted();

describe("A3 drawn wide, left to right in the order a request travels", () => {
  it("draws the same boxes, words and links as the stack, exactly WIDE_WIDTH wide", () => {
    for (const { lang, cloud, plan, wide } of ALL) {
      expect(wide.width, `${lang} ${cloud}`).toBe(WIDE_WIDTH);
      const boxes = (shapes: Shape[]) => shapes.filter((one) => BOXES.includes(one.kind));
      expect(boxes(wide.shapes).map((one) => one.id).toSorted(), `${lang} ${cloud}`).toEqual(boxes(plan.shapes).map((one) => one.id).toSorted());
      expect(words(boxes(wide.shapes)), `${lang} ${cloud}`).toEqual(words(boxes(plan.shapes)));
      expect(wide.links.map((link) => [link.n, link.from, link.to, link.kind]), `${lang} ${cloud}`).toEqual(plan.links.map((link) => [link.n, link.from, link.to, link.kind]));
      for (const one of wide.shapes) expect(one.x >= 0 && one.y >= 0 && one.x + one.w <= WIDE_WIDTH && one.y + one.h <= wide.height, `${lang} ${cloud} ${one.id}`).toBe(true);
      // The icons where the stack has them.
      expect(wide.shapes.filter((one) => one.icon).map((one) => [one.id, one.icon]).toSorted()).toEqual(plan.shapes.filter((one) => one.icon).map((one) => [one.id, one.icon]).toSorted());
    }
  });

  it("puts the columns in the order a request travels: who comes, the run, then each layer", () => {
    for (const { lang, cloud, wide } of ALL) {
      const nodes = nodesOf(of(cloud));
      const at = (id: string) => wide.shapes.find((one) => one.id === id)!;
      const column = (ids: string[]) => ids.map(at);
      const columns = [
        column(wide.shapes.filter((one) => one.kind === "actor").map((one) => one.id)),
        column(wide.shapes.filter((one) => one.kind === "stage").map((one) => one.id)),
        // The account's own layers; a project of the showcase draws its layers as bands, under the account.
        ...LAYERS.map((layer) => column(nodes.filter((node) => !node.project && node.place === layer).map((node) => node.id))),
      ].filter((one) => one.length > 0);
      for (const [i, here] of columns.entries()) {
        // One column: all its boxes at one x.
        expect(new Set(here.map((one) => one.x)).size, `${lang} ${cloud} column ${i}`).toBe(1);
        for (const next of columns.slice(i + 1)) expect(Math.max(...here.map((one) => one.x + one.w)), `${lang} ${cloud} column ${i}`).toBeLessThan(Math.min(...next.map((one) => one.x)));
      }
      // Who comes and the run stand outside the cloud, the layers in it.
      const area = at("cloud");
      for (const one of wide.shapes.filter((shape) => shape.kind === "actor" || shape.kind === "stage")) expect(one.x + one.w, `${lang} ${cloud} ${one.id}`).toBeLessThan(area.x);
      for (const node of nodes) expect(inside(at(node.id), area), `${lang} ${cloud} ${node.id}`).toBe(true);
    }
  });

  it("puts the platform in a band under the flow, at most four to a row, in a lane of its own", () => {
    for (const { lang, cloud, wide } of ALL) {
      const platform = byPlatform(ownNodes(nodesOf(of(cloud)))).map((node) => wide.shapes.find((one) => one.id === node.id)!);
      const flow = wide.shapes.filter((one) => BOXES.includes(one.kind) && !platform.includes(one) && !one.id.startsWith("showcase-"));
      const lane = wide.shapes.find((one) => one.id === `lane-${WORDS[lang].how.map.platformTitle}`)!;
      expect(lane, `${lang} ${cloud}`).toBeDefined();
      const layers = wide.shapes.filter((one) => one.kind === "lane" && one !== lane && !one.id.startsWith("lane-showcase-"));
      for (const box of platform) {
        expect(inside(box, lane), `${lang} ${cloud} ${box.id}`).toBe(true);
        for (const other of flow.filter((one) => one.kind === "node")) expect(box.y, `${lang} ${cloud} ${box.id} under ${other.id}`).toBeGreaterThan(other.y + other.h);
      }
      for (const other of layers) expect(lane.y, `${lang} ${cloud}`).toBeGreaterThan(other.y + other.h);
      const rows = new Map<number, number>();
      for (const box of platform) rows.set(box.y, (rows.get(box.y) ?? 0) + 1);
      for (const [, count] of rows) expect(count).toBeLessThanOrEqual(4);
      // In the order of the platform's parts.
      const order = platform.toSorted((a, b) => a.y - b.y || a.x - b.x).map((one) => one.id);
      expect(order, `${lang} ${cloud}`).toEqual(platform.map((one) => one.id));
    }
  });

  it("overlaps no two boxes, and runs every link at right angles from its box's right edge to the other's left or top", () => {
    for (const { lang, cloud, wide } of ALL) {
      const boxes = wide.shapes.filter((one) => BOXES.includes(one.kind));
      for (const [i, a] of boxes.entries()) for (const b of boxes.slice(i + 1)) expect(apart(a, b), `${lang} ${cloud} ${a.id} ${b.id}`).toBe(true);
      const at = (id: string) => wide.shapes.find((one) => one.id === id)!;
      for (const link of wide.links) {
        const [a, b] = [at(link.from), at(link.to)];
        const [first, last] = [link.points[0]!, link.points.at(-1)!];
        expect(Math.abs(first[0] - (a.x + a.w)) < 0.5 && first[1] > a.y && first[1] < a.y + a.h, `${lang} ${cloud} ${link.n} leaves`).toBe(true);
        const left = Math.abs(last[0] - b.x) < 0.5 && last[1] > b.y && last[1] < b.y + b.h;
        const top = Math.abs(last[1] - b.y) < 0.5 && last[0] > b.x && last[0] < b.x + b.w;
        expect(left || top, `${lang} ${cloud} ${link.n} enters`).toBe(true);
        for (const [i, p] of link.points.slice(1).entries()) {
          const q = link.points[i]!;
          expect(Math.abs(p[0] - q[0]) < 0.5 || Math.abs(p[1] - q[1]) < 0.5, `${lang} ${cloud} ${link.n} at a slant`).toBe(true);
        }
        // Its number outside every box, and apart from every other number.
        for (const box of boxes) expect(link.marker[0] > box.x - 8 && link.marker[0] < box.x + box.w + 8 && link.marker[1] > box.y - 8 && link.marker[1] < box.y + box.h + 8, `${lang} ${cloud} ${link.n} on ${box.id}`).toBe(false);
        for (const other of wide.links) if (other !== link) expect(Math.hypot(link.marker[0] - other.marker[0], link.marker[1] - other.marker[1]), `${lang} ${cloud} ${link.n} ${other.n}`).toBeGreaterThanOrEqual(17);
      }
      expect(lineCrossings(wide.links.map((link) => link.points)), `${lang} ${cloud}`).toBe(0);
    }
  });

  it("draws a cloud with only a platform as the band alone, GitHub straight into its identities", () => {
    for (const lang of LANGS) {
      const gcp = blueprints(lang).find((one) => one.cloud === "gcp")!;
      expect(gcp.wide.shapes.filter((one) => one.kind === "lane" && !one.id.startsWith("lane-showcase-"))).toHaveLength(1);
      // Google's run deploys with an approval, and no line of it enters the band: it keeps no state of Terraform there.
      expect(gcp.wide.links.map((link) => [link.from, link.to])).toEqual([["github", "identity"], ["owner", "deploy"]]);
      const at = (id: string) => gcp.wide.shapes.find((one) => one.id === id)!;
      // GitHub first, above the run, so that its line into the band runs over every stage.
      expect(at("github").y + at("github").h, lang).toBeLessThan(at("stage-build").y);
      expect(at("github").y, lang).toBeLessThan(at("owner").y);
      const github = gcp.wide.links[0]!.points;
      expect(github[0]![1], lang).toBe(github[1]![1]);
    }
    // And any other: AWS's platform alone, its run gone.
    const platform = nodesOf(of("aws")).filter((node) => (PLATFORM as string[]).includes(node.place));
    const alone = wideBlueprint(platform, [{ from: "github", to: "identity", kind: "control", label: null, evidence: [] }], [], null, W);
    expect(alone.shapes.filter((one) => one.kind === "lane")).toHaveLength(1);
    expect(alone.links[0]!.points).toHaveLength(2);
  });

  it("stops at a link that runs backwards, and at one that cannot run without crossing a box", () => {
    const nodes = nodesOf(of("aws"));
    const links = linksOf("aws", of("aws"), JOBS, approves);
    expect(() => wideBlueprint(nodes, links, stagesOf("aws", SITE), null, W)).not.toThrow();
    expect(() => wideBlueprint(nodes, [...links, { from: "files", to: "cdn", kind: "request", label: null, evidence: [] }], stagesOf("aws", SITE), null, W)).toThrow(/does not run forwards/);
  });

  it("counts lines that cross, and not lines that only meet", () => {
    expect(lineCrossings([[[0, 10], [100, 10]], [[50, 0], [50, 20]]])).toBe(1);
    expect(lineCrossings([[[0, 10], [100, 10]], [[50, 10], [50, 20]]])).toBe(0);
    expect(lineCrossings([[[0, 10], [40, 10]], [[50, 0], [50, 20]]])).toBe(0);
  });

  it("is shown by the page only where it is drawn at its full size or larger, else the stack, one cloud to a row", () => {
    const css = readFileSync(new URL("../src/styles/site.css", import.meta.url), "utf8");
    expect(css).toContain(`@container maps (min-width: ${WIDE_WIDTH}px)`);
    expect(css).toContain('.blueprints svg[id$="-wide"] { display: none; max-width: 1400px; }');
    expect(css).toContain(".blueprints { display: grid; gap: 2.5rem; grid-template-columns: minmax(0, 1fr); container: maps / inline-size; }");
    const page = readFileSync(new URL("../src/pages/[...lang]/how.astro", import.meta.url), "utf8");
    expect(page).toContain("<Blueprint id={`blueprint-${cloud}-wide`} plan={wide} labelledby={`blueprint-${cloud}`} describedby=\"map-lead\" twin={`blueprint-${cloud}-picture`} cloud={cloud} />");
    expect(page).toContain("<Blueprint id={`blueprint-${cloud}-picture`} plan={plan} labelledby={`blueprint-${cloud}`} describedby=\"map-lead\" twin={`blueprint-${cloud}-wide`} cloud={cloud} />");
  });
});

describe("the Google showcase, apart on Google's map", () => {
  it("draws each project of the showcase as its own group under the others, with its nodes alone, in both drawings", () => {
    for (const lang of LANGS) {
      const until = day(lang, showcaseUntil());
      for (const { cloud, plan, wide } of blueprints(lang)) {
        for (const drawn of [plan, wide]) {
          const groups = drawn.shapes.filter((one) => one.id === "showcase-site" || one.id === "showcase-live");
          if (cloud !== "gcp") {
            expect(groups, `${lang} ${cloud}`).toEqual([]);
            continue;
          }
          expect(groups.map((one) => one.id), lang).toEqual(["showcase-site", "showcase-live"]);
          const at = (id: string) => drawn.shapes.find((one) => one.id === id)!;
          const account = at("account");
          for (const group of groups) {
            const said = group.lines.map((line) => line.text).join(" ");
            expect(said, `${lang} ${group.id}`).toContain(group.id);
            expect(said, `${lang} ${group.id}`).toContain(until);
            expect(group.kind).toBe("boundary");
            expect(group.dashed).toBe(true);
            expect(group.y, `${lang} ${group.id}`).toBeGreaterThanOrEqual(account.y + account.h);
            expect(inside(group, at("cloud")), `${lang} ${group.id}`).toBe(true);
            const own = drawn.shapes.filter((one) => one.kind === "node" && one.id.startsWith(`${group.id}-`));
            expect(own.length, `${lang} ${group.id}`).toBeGreaterThan(0);
            for (const box of own) expect(inside(box, group), `${lang} ${box.id}`).toBe(true);
            for (const box of drawn.shapes.filter((one) => BOXES.includes(one.kind) && !one.id.startsWith(`${group.id}-`))) expect(apart(box, group), `${lang} ${box.id} in ${group.id}`).toBe(true);
          }
          expect(apart(groups[0]!, groups[1]!), lang).toBe(true);
          // Nothing of the showcase in the cloud's own project, and nothing of it in a link.
          for (const box of drawn.shapes.filter((one) => one.kind === "node" && !one.id.startsWith("showcase-"))) expect(inside(box, account), `${lang} ${box.id}`).toBe(true);
          expect(drawn.links.flatMap((link) => [link.from, link.to]).filter((id) => id.startsWith("showcase-"))).toEqual([]);
        }
      }
    }
  });

  it("knows each block's project by what it names, and stops at one it does not know, or at two", () => {
    const block = (...body: string[]): Resource => ({ stack: "bootstrap/gcp", type: "google_project_iam_member", name: "x", settings: [], many: null, parent: null, body });
    expect(projectOf(block("  project = var.project_id"))).toBeNull();
    expect(projectOf(block("  project = var.site_project_id"))).toBe("showcase-site");
    expect(projectOf(block('  service_account_id = "projects/${var.live_project_id}/serviceAccounts/x"'))).toBe("showcase-live");
    expect(projectOf(block("  billing_account = data.google_project.live.billing_account"))).toBe("showcase-live");
    expect(projectOf({ ...block("  project = var.other_project_id"), type: "aws_iam_role" })).toBeNull();
    expect(() => projectOf(block("  project = var.other_project_id"))).toThrow(/does not know: var.other_project_id/);
    expect(() => projectOf(block("  project = var.live_project_id", '  member = "x@${var.site_project_id}"'))).toThrow(/two projects/);
    // A part in another project than its owner's.
    const owner: Resource = { ...block("  project = var.live_project_id"), type: "google_pubsub_topic", name: "t" };
    const part: Resource = { ...block("  project = var.site_project_id"), type: "google_pubsub_topic_iam_member", name: "m", parent: "google_pubsub_topic.t" };
    expect(() => nodesOf([owner, part])).toThrow(/another project/);
  });

  it("draws a project's layers before its platform, each in a lane of its own, and stops at end days that are not one", () => {
    const live = nodesOf(of("gcp")).filter((one) => one.project === "showcase-live");
    // The receiver on Google: Cloud Run in Compute, Firestore in Data, then the platform with its stop.
    expect(showcases(live)[0]![1].map((one) => one.place)).toEqual(["compute", "data", ...live.filter((one) => !LAYERS.includes(one.place as never)).map((one) => one.place).toSorted((a, b) => PLATFORM.indexOf(a as never) - PLATFORM.indexOf(b as never))]);
    for (const { lang, cloud, wide, plan } of ALL.filter((one) => one.cloud === "gcp")) {
      for (const drawn of [wide, plan]) {
        const at = (id: string) => drawn.shapes.find((one) => one.id === id)!;
        const lanes = ["lane-showcase-live-compute", "lane-showcase-live-data", "lane-showcase-live"].map(at);
        for (const [i, lane] of lanes.entries()) expect(lane, `${lang} ${cloud} ${i}`).toBeDefined();
        for (let i = 1; i < lanes.length; i += 1) expect(lanes[i - 1]!.y + lanes[i - 1]!.h, lang).toBeLessThanOrEqual(lanes[i]!.y);
        expect(inside(at("showcase-live-receiver"), lanes[0]!), lang).toBe(true);
        expect(inside(at("showcase-live-feed"), lanes[1]!), lang).toBe(true);
        for (const lane of lanes) expect(inside(lane, at("showcase-live")), lang).toBe(true);
      }
    }
    expect(showcaseUntil()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(() => showcaseUntil([{ name: "a", clouds: ["gcp"], night: "stays" }])).toThrow(/0 end days/);
    expect(() => showcaseUntil([{ name: "a", clouds: ["gcp"], night: "stays", until: "2027-01-01" }, { name: "b", clouds: ["gcp"], night: "stays", until: "2027-02-01" }])).toThrow(/2 end days/);
  });
});
