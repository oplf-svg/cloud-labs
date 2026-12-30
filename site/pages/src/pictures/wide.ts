// A3 drawn wide, for a screen that has room: the same nodes and links as the blueprint of blueprint.ts, laid out left to right
// in the order that a request travels (who comes, the site's run, then each layer of the cloud) with the platform as a band
// of boxes along the bottom. Each link runs through the gaps between columns, at right angles, and is numbered where it
// leaves its box. Exactly WIDE_WIDTH wide, so that the page shows it only where it is drawn at its full size or larger (site.css
// names the same width) and no text is ever under 12 pixels; on a narrower screen the page shows the blueprint as a stack.
import type { Blueprint, BlueprintWords, Drawn, Glyph, Layer, Link, Node, Platform, Region, Shape } from "./blueprint.ts";
import { byLayer, byPlatform, crossings, LAYERS, madeByDeploy, ownNodes, PLATFORM, showcases } from "./blueprint.ts";
import { iconPath, OFFICIAL } from "./icons.ts";
import { breakLines } from "./map.ts";
import type { Job } from "./workflows.ts";

export const WIDE_WIDTH = 1100;
const PAD = 4;
const GAP = 6;
const LINE = 16;
const MONO = 7.8;
const SANS = 7.0;
/** Between two columns: room for each link's number where it leaves its box, and for the lines that run up and down. */
const COLUMN_GAP = 64;
/** Inside an area, around what it holds. */
const INSET = 10;
/** The widths of the columns outside the cloud: who comes, and the site's run. */
const ACTORS = 150;
const STAGES = 140;
/** The most boxes in a row of the platform's band. */
const BAND = 4;
/** Between two lines that run side by side, and between a box's corner and where a line may leave or enter it. */
const STEP = 8;
const MARKER = 18;
const TALL = 2 * LINE + 12;

const fit = (text: string, width: number, char: number) => text.length * char + 12 <= width;
const isPlatform = (node: Node) => (PLATFORM as string[]).includes(node.place);

/** Where each box stands: in which column, or in the band. */
type Place = { column: number } | { band: true };

export function wideBlueprint(nodes: Node[], links: Link[], stages: Job[], region: Region | null, words: BlueprintWords, official = OFFICIAL, approves: (job: Job) => boolean = (job) => job.deploys): Blueprint {
  const shapes: Shape[] = [];
  const places = new Map<string, Place>();
  const box = (id: string, x: number, y: number, w: number, kind: Shape["kind"], given: Shape["lines"], glyph?: Glyph, extra: Partial<Shape> = {}) => {
    const room = glyph ? 24 : 0;
    const lines = given.flatMap((line) => breakLines(line.text, Math.floor((w - room - 12) / (line.style === "code" ? MONO : SANS)), false).map((text) => ({ text, style: line.style })));
    for (const line of lines) if (!fit(line.text, w - room, line.style === "code" ? MONO : SANS)) throw new Error(`"${line.text}" does not fit its box`);
    // Every box at least as tall as two lines, so that a line between two of them can run level.
    const shape: Shape = { id, x, y, w, h: Math.max(lines.length * LINE + 12, TALL), kind, lines, ...(glyph ? { glyph } : {}), ...extra };
    shapes.push(shape);
    return shape;
  };
  const nodeLines = (node: Node): Shape["lines"] => [
    ...(isPlatform(node) ? [{ text: words.platform[node.place as Platform], style: "title" as const }] : []),
    ...(node.product ? [{ text: node.product, style: "note" as const }] : []),
    { text: madeByDeploy(node) ? words.byDeploy : words.count(node.resources.length), style: "note" as const },
  ];
  const nodeExtra = (node: Node): Partial<Shape> => ({ resources: node.resources, ...(official && node.icon ? { icon: iconPath(node.icon) } : {}) });

  // The columns outside the cloud. Who comes, with whoever approves above GitHub, so that their lines never cross. With no layer,
  // GitHub's line runs level into the band at its own height, so GitHub stands first, above the site's run.
  const own = ownNodes(nodes);
  const layers = LAYERS.filter((layer) => own.some((node) => node.place === layer));
  const order = layers.length === 0 ? (["visitor", "github", "owner"] as const) : (["visitor", "owner", "github"] as const);
  const actors = order.filter((id) => links.some((link) => link.from === id));
  const outside: { width: number; items: { id: string; lines: Shape["lines"]; kind: Shape["kind"] }[] }[] = [{ width: ACTORS, items: actors.map((id) => ({ id, lines: [{ text: words.actor[id], style: "note" as const }], kind: "actor" as const })) }];
  if (stages.length > 0) outside.push({ width: STAGES, items: stages.map((job, i) => ({ id: i === stages.length - 1 ? "deploy" : `stage-${job.id}`, lines: [{ text: job.id.replace(/-(?:aws|azure|gcp)$/, ""), style: "code" as const }, ...(job.deploys && approves(job) ? [{ text: words.approval, style: "note" as const }] : [])], kind: "stage" as const })) });
  // The nodes of the cloud's own projects; those of the showcase's projects stand apart, under them.
  const platform = byPlatform(own);

  // Across: the outside columns, then the cloud, its account, and the lanes of the layers in it, side by side.
  const cloudX = PAD + outside.reduce((sum, one) => sum + one.width + COLUMN_GAP, 0);
  const cloudW = WIDE_WIDTH - PAD - cloudX;
  const accountX = cloudX + INSET;
  const accountW = cloudW - 2 * INSET;
  const lanesW = accountW - 2 * INSET;
  const laneW = layers.length > 0 ? (lanesW - (layers.length - 1) * COLUMN_GAP) / layers.length : 0;
  const laneX = (i: number) => accountX + INSET + i * (laneW + COLUMN_GAP);
  // Down: the cloud's title, the account's, then the lanes' titles, and where every column's boxes begin.
  const cloudY = PAD;
  const accountY = cloudY + LINE + 10;
  const laneY = accountY + LINE + 10;
  const laneTitle = (layer: Layer) => (region && region.layer === layer ? `${words.layer[layer]} · ${region.kind === "region" ? words.region(region.where) : words.settingsIn(region.where)}` : words.layer[layer]);
  const titles = layers.map((layer) => breakLines(laneTitle(layer), Math.floor((laneW - 12) / SANS), false));
  for (const line of titles.flat()) if (!fit(line, laneW, SANS)) throw new Error(`"${line}" does not fit its lane`);
  const top = laneY + Math.max(0, ...titles.map((lines) => lines.length)) * LINE + 12;

  // The layers' boxes, each lane a column, from the top.
  let bottom = top;
  layers.forEach((layer, i) => {
    let y = top;
    for (const node of own.filter((one) => one.place === layer)) {
      const shape = box(node.id, laneX(i) + INSET, y, laneW - 2 * INSET, "node", nodeLines(node), node.glyph, nodeExtra(node));
      places.set(node.id, { column: outside.length + i });
      y += shape.h + 2 * GAP;
    }
    bottom = Math.max(bottom, y);
  });
  // The outside columns. With no layer, who comes stands level with the band, so that a line from it runs straight in.
  outside.forEach((column, c) => {
    const x = PAD + outside.slice(0, c).reduce((sum, one) => sum + one.width + COLUMN_GAP, 0);
    // The site's run begins under the first of who comes, so that a line from it into the cloud runs over no stage.
    let y = c === 0 ? top : Math.max(top, ...shapes.filter((one) => one.id === outside[0]!.items[0]?.id).map((one) => one.y + one.h + 3 * GAP));
    for (const item of column.items) {
      const shape = box(item.id, x, y, column.width, item.kind, item.lines);
      places.set(item.id, { column: c });
      y += shape.h + 2 * GAP;
    }
    bottom = Math.max(bottom, y);
  });
  for (const [i, layer] of layers.entries()) shapes.push({ id: `lane-${laneTitle(layer)}`, x: laneX(i), y: laneY - 6, w: laneW, h: bottom - laneY + 6, kind: "lane", lines: titles[i]!.map((text) => ({ text, style: "note" as const })), dashed: true });

  // A corridor between the columns and the band, for the lines that enter a box of the band from above.
  const fromAbove = links.filter((link) => platform.some((node) => node.id === link.to));
  // With no layer, the band stands right under the account's title.
  const corridorY = layers.length === 0 ? laneY - 2 * GAP : bottom + 2 * GAP;
  const bandY = corridorY + (fromAbove.length + 1) * STEP + 2 * GAP;
  /** A band of platform boxes in a lane, at most BAND to a row, from `top`; where it ends. */
  const band = (list: Node[], top: number, id: string, heading = words.platformTitle) => {
    const title = breakLines(heading, Math.floor((lanesW - 12) / SANS), false);
    const inside = lanesW - 2 * INSET;
    const per = Math.min(BAND, list.length);
    // As wide as in a full row, however few: a project of one box draws a box, not a bar.
    const w = (inside - (BAND - 1) * 2 * GAP) / BAND;
    let y = top + title.length * LINE + 12;
    for (let i = 0; i < list.length; i += per) {
      let tallest = 0;
      list.slice(i, i + per).forEach((node, j) => {
        tallest = Math.max(tallest, box(node.id, accountX + 2 * INSET + j * (w + 2 * GAP), y, w, "node", nodeLines(node), node.glyph, nodeExtra(node)).h);
        places.set(node.id, { band: true });
      });
      y += tallest + 2 * GAP;
    }
    shapes.push({ id, x: accountX + INSET, y: top - 6, w: lanesW, h: y - top + 6, kind: "lane", lines: title.map((text) => ({ text, style: "note" as const })), dashed: true });
    return y;
  };
  const bandBottom = platform.length > 0 ? band(platform, bandY, `lane-${words.platformTitle}`) : bandY;
  const accountBottom = Math.max(bottom, bandBottom) + INSET;
  shapes.push({ id: "account", x: accountX, y: accountY, w: accountW, h: accountBottom - accountY, kind: "boundary", lines: [{ text: words.account, style: "note" }], dashed: true });
  // Each project of the showcase, apart, under the others: its own platform, and when it goes.
  let groupsBottom = accountBottom;
  for (const [project, here] of showcases(nodes)) {
    const top = groupsBottom + 2 * INSET;
    const title = breakLines(words.showcase(project), Math.floor((accountW - 12) / SANS), false);
    for (const line of title) if (!fit(line, accountW, SANS)) throw new Error(`"${line}" does not fit its project`);
    // Its layers, each a band of its own, then its platform.
    let next = top + title.length * LINE + 16;
    for (const [layer, list] of byLayer(here)) next = band(list, next, `lane-${project}-${layer}`, words.layer[layer]) + 2 * GAP + 6;
    const platform = byPlatform(here);
    const end = (platform.length > 0 ? band(platform, next, `lane-${project}`) : next - 2 * GAP - 6) + INSET;
    shapes.push({ id: project, x: accountX, y: top, w: accountW, h: end - top, kind: "boundary", lines: title.map((text) => ({ text, style: "note" as const })), dashed: true });
    groupsBottom = end;
  }
  shapes.push({ id: "cloud", x: cloudX, y: cloudY, w: cloudW, h: groupsBottom + INSET - cloudY, kind: "cloud", lines: [{ text: words.cloud, style: "title" }] });
  // With no layer and no run, who comes stands level with the band's first row.
  if (layers.length === 0 && outside.length === 1) {
    const first = shapes.find((one) => places.get(one.id) && "band" in places.get(one.id)!)!;
    let y = first.y + first.h / 2;
    const own = shapes.filter((one) => places.get(one.id) && "column" in places.get(one.id)! && (places.get(one.id) as { column: number }).column === 0);
    const tall = own.reduce((sum, one) => sum + one.h + 2 * GAP, -2 * GAP);
    y -= tall / 2;
    for (const one of own) {
      one.y = y;
      y += one.h + 2 * GAP;
    }
  }

  // The links. Each leaves its box on the right and enters the other on the left, or from above where it is in the band but
  // not first in its row; between, it runs in a channel of the gap after its own column.
  const find = (id: string) => shapes.find((one) => one.id === id)!;
  const columnOf = (id: string) => {
    const place = places.get(id);
    if (!place) throw new Error(`${id} has no place in the wide blueprint`);
    return "column" in place ? place.column : Infinity;
  };
  const columns = outside.length + layers.length;
  /** Where the gap after a column begins, at its boxes' right edge, and where it ends, at the next column's boxes' left edge. */
  const columnX = (column: number) => (column < outside.length ? PAD + outside.slice(0, column).reduce((sum, one) => sum + one.width + COLUMN_GAP, 0) : laneX(column - outside.length) + INSET);
  const columnW = (column: number) => (column < outside.length ? outside[column]!.width : laneW - 2 * INSET);
  const gapStart = (column: number) => columnX(column) + columnW(column);
  const gapEnd = (column: number) => (column + 1 < columns ? columnX(column + 1) : column + 1 === outside.length ? accountX + 2 * INSET : WIDE_WIDTH - PAD);
  const leftmost = (shape: Shape) => !shapes.some((one) => one !== shape && places.has(one.id) && "band" in places.get(one.id)! && one.y === shape.y && one.x < shape.x);
  const boxes = shapes.filter((one) => places.has(one.id));
  const free = (x1: number, x2: number, y: number, except: string[]) => !boxes.some((one) => !except.includes(one.id) && Math.max(x1, x2) > one.x + 1 && Math.min(x1, x2) < one.x + one.w - 1 && y > one.y - 2 && y < one.y + one.h + 2);

  // Where each link leaves and enters: on each side of a box, spread evenly, in the order of where the other end is.
  type Port = { link: number; other: number };
  const out = new Map<string, Port[]>();
  const into = new Map<string, Port[]>();
  const add = (map: Map<string, Port[]>, id: string, port: Port) => map.set(id, [...(map.get(id) ?? []), port]);
  links.forEach((link, i) => {
    const [a, b] = [find(link.from), find(link.to)];
    if (columnOf(link.from) >= Math.min(columnOf(link.to), columns)) throw new Error(`the link from ${link.from} to ${link.to} does not run forwards`);
    add(out, link.from, { link: i, other: b.y + b.h / 2 });
    if (columnOf(link.to) !== Infinity || leftmost(b)) add(into, link.to, { link: i, other: a.y + a.h / 2 });
  });
  // A link that alone leaves its box and alone enters the other, where the two stand level with each other, runs level.
  const level = new Map<number, number>();
  links.forEach((link, i) => {
    if (out.get(link.from)!.length !== 1 || into.get(link.to)?.length !== 1) return;
    const [a, b] = [find(link.from), find(link.to)];
    const [low, high] = [Math.max(a.y, b.y) + STEP, Math.min(a.y + a.h, b.y + b.h) - STEP];
    if (low <= high) level.set(i, (low + high) / 2);
  });
  const portY = (map: Map<string, Port[]>, id: string, link: number) => {
    if (level.has(link)) return level.get(link)!;
    const shape = find(id);
    const ports = map.get(id)!.toSorted((p, q) => p.other - q.other || p.link - q.link);
    if (ports.length === 1) return shape.y + shape.h / 2;
    if ((ports.length + 1) * MARKER > shape.h + MARKER) throw new Error(`more lines leave or enter ${id} than it has room for`);
    const at = ports.findIndex((port) => port.link === link);
    return shape.y + shape.h / 2 + (at - (ports.length - 1) / 2) * MARKER;
  };

  // The channels of each gap, one for each line that runs up or down in it, in an order that crosses no other line.
  type Route = { link: number; points: [number, number][]; marker: [number, number] };
  const route = (i: number, channel: (gap: number, i: number) => number, corridor: (i: number) => number): Route => {
    const link = links[i]!;
    const [a, b] = [find(link.from), find(link.to)];
    const from = columnOf(link.from);
    const toColumn = columnOf(link.to);
    const entering = toColumn !== Infinity || leftmost(b);
    let sy = portY(out, link.from, i);
    // A line that alone leaves its box leaves it level with where it enters the other, where it can.
    if (entering && out.get(link.from)!.length === 1) {
      const ty = portY(into, link.to, i);
      if (ty >= a.y + STEP && ty <= a.y + a.h - STEP) sy = ty;
    }
    const start: [number, number] = [a.x + a.w, sy];
    const marker: [number, number] = [a.x + a.w + 15, sy];
    if (entering) {
      const ty = portY(into, link.to, i);
      const end: [number, number] = [b.x, ty];
      // Straight, where nothing stands between.
      if (Math.abs(sy - ty) < 0.5 && free(start[0], end[0], sy, [link.from, link.to])) return { link: i, points: [start, end], marker: [(start[0] + end[0]) / 2, sy] };
      const first = channel(from, i);
      // Into the band level with its box, where nothing stands on the way; otherwise as across the columns before the cloud.
      const target = toColumn === Infinity ? columns : toColumn;
      if (target === from + 1 || (toColumn === Infinity && free(first, end[0], ty, [link.from, link.to]))) return { link: i, points: [start, [first, sy], [first, ty], end], marker };
      // Across a column or more: along the first height where nothing stands, then down or up in the gap before the target.
      const last = channel(target - 1, i);
      const heights = [sy, ty, ...boxes.filter((one) => { const c = columnOf(one.id); return c > from && c < target; }).map((one) => one.y + one.h + GAP)];
      const y = heights.find((h) => free(first, last, h, [link.from, link.to]));
      if (y === undefined) throw new Error(`the link from ${link.from} to ${link.to} finds no way across`);
      return { link: i, points: [start, [first, sy], [first, y], [last, y], [last, ty], end], marker };
    }
    // Into a box of the band from above, through the corridor.
    const first = channel(from, i);
    const y = corridor(i);
    const tx = b.x + b.w / 2;
    return { link: i, points: [start, [first, sy], [first, y], [tx, y], [tx, b.y]], marker };
  };
  // Which links run in which gap, and the corridor's order: each tried in every order, the first with no lines crossing kept.
  const inGap = new Map<number, number[]>();
  links.forEach((_, i) => route(i, (gap, own) => {
    if (!(inGap.get(gap) ?? []).includes(own)) inGap.set(gap, [...(inGap.get(gap) ?? []), own]);
    return gapStart(gap) + 30;
  }, () => corridorY));
  const permutations = <T,>(list: T[]): T[][] => (list.length <= 1 ? [list] : list.flatMap((one, i) => permutations([...list.slice(0, i), ...list.slice(i + 1)]).map((rest) => [one, ...rest])));
  const gaps = [...inGap.keys()];
  const orders = gaps.map((gap) => permutations(inGap.get(gap)!));
  const corridorOrders = permutations(fromAbove.map((link) => links.indexOf(link)));
  // The best order found: its routes and how many lines cross in it.
  const found: { routes: Route[]; crossed: number } = { routes: [], crossed: Infinity };
  const choose = (g: number, chosen: number[][]) => {
    if (found.crossed === 0) return;
    if (g < gaps.length) {
      for (const order of orders[g]!) choose(g + 1, [...chosen, order]);
      return;
    }
    for (const corridorOrder of corridorOrders) {
      const channel = (gap: number, i: number) => {
        const order = chosen[gaps.indexOf(gap)] ?? [i];
        const k = order.indexOf(i);
        // The channels sit to the right of where the numbers stand, spread over the rest of the gap.
        const room = gapEnd(gap) - gapStart(gap) - 28 - STEP;
        if (room < order.length * STEP) throw new Error(`more lines run in the gap after column ${gap} than it has room for`);
        return gapStart(gap) + 28 + (k + 1) * (room / (order.length + 1));
      };
      const corridor = (i: number) => corridorY + (corridorOrder.indexOf(i) + 1) * STEP;
      const routes = links.map((_, i) => route(i, channel, corridor));
      const crossed = lineCrossings(routes.map((one) => one.points));
      if (crossed < found.crossed) Object.assign(found, { routes, crossed });
    }
  };
  choose(0, []);
  // A corner where a line does not turn is left out.
  const tidy = (points: [number, number][]) => points.filter((point, i) => i === 0 || i === points.length - 1 || !((Math.abs(point[0] - points[i - 1]![0]) < 0.5 && Math.abs(point[1] - points[i - 1]![1]) < 0.5) || (Math.abs(points[i - 1]![0] - point[0]) < 0.5 && Math.abs(point[0] - points[i + 1]![0]) < 0.5) || (Math.abs(points[i - 1]![1] - point[1]) < 0.5 && Math.abs(point[1] - points[i + 1]![1]) < 0.5)));
  const drawn: Drawn[] = found.routes.map((one) => ({ n: one.link + 1, from: links[one.link]!.from, to: links[one.link]!.to, kind: links[one.link]!.kind, points: tidy(tidy(one.points)), marker: one.marker }));
  const height = shapes.find((one) => one.id === "cloud")!.y + shapes.find((one) => one.id === "cloud")!.h + PAD;
  const plan = { width: WIDE_WIDTH, height: Math.max(height, ...shapes.map((one) => one.y + one.h + PAD)), shapes, links: drawn };
  const crossed = crossings(plan);
  if (crossed.length > 0) throw new Error(crossed[0]);
  if (found.crossed > 0) throw new Error(`${found.crossed} lines cross another in every order of the channels`);
  return plan;
}

/** How many times two lines cross, where neither ends: each pair of a level piece of one and an upright piece of the other. */
export function lineCrossings(lines: [number, number][][]): number {
  const pieces = lines.map((points) => points.slice(1).map((point, i) => [points[i]!, point] as const));
  let count = 0;
  for (const [i, one] of pieces.entries()) {
    for (const other of pieces.slice(i + 1)) {
      for (const [[ax, ay], [bx, by]] of one) {
        for (const [[cx, cy], [dx, dy]] of other) {
          const level = (y1: number, y2: number) => Math.abs(y1 - y2) < 0.5;
          const cross = (hx1: number, hx2: number, hy: number, vx: number, vy1: number, vy2: number) => vx > Math.min(hx1, hx2) + 0.5 && vx < Math.max(hx1, hx2) - 0.5 && hy > Math.min(vy1, vy2) + 0.5 && hy < Math.max(vy1, vy2) - 0.5;
          if (level(ay, by) && !level(cy, dy) && cross(ax, bx, ay, cx, cy, dy)) count += 1;
          else if (!level(ay, by) && level(cy, dy) && cross(cx, dx, cy, ax, ay, by)) count += 1;
        }
      }
    }
  }
  return count;
}
