import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { LAYERS, linksOf, nodesOf, PLATFORM, stagesOf, type Shape } from "../src/pictures/blueprint.ts";
import { RESOURCES, TERRAFORM, WORKFLOWS, workflow } from "../src/pictures/lab.ts";
import { approves, blueprints } from "../src/pictures/pictures.ts";
import { lineCrossings, WIDE_WIDTH, wideBlueprint } from "../src/pictures/wide.ts";
import { WORDS } from "../src/text/recordings.ts";
import { LANGS } from "../src/text/types.ts";

const JOBS = WORKFLOWS.flatMap(({ jobs }) => jobs);
const SITE = workflow("site.yml").jobs;
const of = (cloud: string) => RESOURCES.filter((one) => TERRAFORM.find((stack) => stack.folder === one.stack)!.clouds[0] === cloud);
const W = { actor: { visitor: "Visitor", github: "GitHub Actions", owner: "Required reviewer" }, cloud: "C", account: "A", region: (x: string) => x, settingsIn: (x: string) => x, layer: { delivery: "D", compute: "Co", data: "Da" }, platform: { identity: "I", state: "S", cost: "Ct", monitoring: "M", other: "O" }, platformTitle: "P", approval: "a", count: (n: number) => String(n) };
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
        ...LAYERS.map((layer) => column(nodes.filter((node) => node.place === layer).map((node) => node.id))),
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
      const platform = nodesOf(of(cloud)).filter((node) => (PLATFORM as string[]).includes(node.place)).toSorted((a, b) => PLATFORM.indexOf(a.place as (typeof PLATFORM)[number]) - PLATFORM.indexOf(b.place as (typeof PLATFORM)[number])).map((node) => wide.shapes.find((one) => one.id === node.id)!);
      const flow = wide.shapes.filter((one) => BOXES.includes(one.kind) && !platform.includes(one));
      const lane = wide.shapes.find((one) => one.id === `lane-${WORDS[lang].how.map.platformTitle}`)!;
      expect(lane, `${lang} ${cloud}`).toBeDefined();
      const layers = wide.shapes.filter((one) => one.kind === "lane" && one !== lane);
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
      expect(gcp.wide.shapes.filter((one) => one.kind === "lane")).toHaveLength(1);
      expect(gcp.wide.links.map((link) => [link.from, link.to, link.points.length])).toEqual([["github", "identity", 2]]);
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
    expect(page).toContain("<Blueprint id={`blueprint-${cloud}-wide`} plan={wide} labelledby={`blueprint-${cloud}`} describedby=\"map-lead\" twin={`blueprint-${cloud}-picture`} />");
    expect(page).toContain("<Blueprint id={`blueprint-${cloud}-picture`} plan={plan} labelledby={`blueprint-${cloud}`} describedby=\"map-lead\" twin={`blueprint-${cloud}-wide`} />");
  });
});
