// Lays out the pictures: boxes, lines and words at fixed places, from the data alone. The page turns this into SVG, so a test
// can compare every box and line with the files without a browser. Units are the SVG's: the picture is 320 wide, the
// narrowest screen leaves (288 of 320), so that no text is ever drawn smaller than 12 pixels, and grows with the page up to twice that.
import type { Job } from "./workflows.ts";

export const WIDTH = 288;
const PAD = 4;
const GAP = 6;
const ROW = 64;
const BOX = 32;
const TALL = 44;
/** The width of a character of the monospaced font (0.632 of its size, measured in Chrome) at a job name's 12 pixels, with room to spare. A browser test holds every text to its box. */
export const CHAR = 7.8;
const LINE = 16;

export interface Box {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  /** The name, in the monospaced font, and under it a word or none. */
  name: string;
  /** The name as it is drawn: on one line, or broken after its last hyphen where the box is too narrow for it. */
  lines: string[];
  note?: string;
  /** A person has to approve it. */
  strong?: boolean;
}
export interface Edge {
  from: string;
  to: string;
  /** The corners of the line, from where it begins to where it ends, at the arrow. */
  points: [number, number][];
  dashed?: boolean;
}
export interface Frame {
  x: number;
  y: number;
  w: number;
  h: number;
  /** Its title, and under it the file it is drawn from, in the monospaced font. */
  title?: string;
  file?: string;
  /** Or lines of text that fill it: the gate. */
  lines?: string[];
}
export interface Plan {
  width: number;
  height: number;
  frames: Frame[];
  boxes: Box[];
  edges: Edge[];
}

const fits = (text: string, width: number, char = CHAR) => text.length * char + 12 <= width;

/** A job's name on one line, or, where the box is too narrow, broken after its last hyphen: look-azure as look- and azure. */
export function broken(name: string, width: number): string[] {
  if (fits(name, width)) return [name];
  const at = name.lastIndexOf("-");
  const lines = [name.slice(0, at + 1), name.slice(at + 1)];
  if (at < 1 || at === name.length - 1 || !lines.every((line) => fits(line, width))) throw new Error(`the name ${name} does not fit its box`);
  return lines;
}

/** Where each job of one workflow stands: a row for each depth of needs, a column for each cloud where a row has more than one job. */
function place(jobs: Job[], depth: Map<string, number>, clouds: string[], top: number, left: number, inner: number, note: (job: Job) => string | undefined, strong: (job: Job) => boolean): Box[] {
  const rows = Math.max(...depth.values()) + 1;
  // Lanes: the clouds that the jobs use, and one for jobs of no cloud if such a job shares a row with a job of a cloud. Jobs of no
  // cloud alone in a row (site.yml's build and supersede) stand side by side, and take no lane from the clouds below them.
  const shared = (lane: string) => jobs.some((job) => (job.clouds[0] ?? "") === lane && jobs.some((other) => depth.get(other.id) === depth.get(job.id) && other.clouds.length > 0));
  const lanes = ["", ...clouds].filter((lane) => (lane === "" ? shared("") : jobs.some((job) => job.clouds.includes(lane))));
  const boxes: Box[] = [];
  let y = top;
  for (let row = 0; row < rows; row += 1) {
    const here = jobs.filter((job) => depth.get(job.id) === row);
    const inRow: Box[] = [];
    const lanesHere = here.map((job) => job.clouds[0] ?? "");
    const byLane = new Set(lanesHere).size === here.length && lanes.length > 1 && !(here.length === 1 && lanesHere[0] === "");
    const columns = byLane ? lanes.length : here.length;
    const w = Math.min(160, (inner - (columns - 1) * GAP) / columns);
    here.forEach((job, i) => {
      const column = byLane ? lanes.indexOf(lanesHere[i]!) : i;
      const span = columns * w + (columns - 1) * GAP;
      const x = left + (inner - span) / 2 + column * (w + GAP);
      const said = note(job);
      const lines = broken(job.id, w);
      const h = (said ? TALL : BOX) + (lines.length - 1) * LINE;
      inRow.push({ id: job.id, x, y, w, h, name: job.id, lines, ...(said ? { note: said } : {}), ...(strong(job) ? { strong: true } : {}) });
    });
    // Each row as tall as its tallest box, and the same room below it for the lines as between rows of single lines.
    const tallest = Math.max(...inRow.map((box) => box.h));
    for (const box of inRow) box.h = tallest;
    boxes.push(...inRow);
    y += Math.max(ROW, tallest + ROW - TALL);
  }
  return boxes;
}

/** A line from the middle of one box's bottom to the middle of the other's top. */
const edge = (from: Box, to: Box): Edge => ({ from: from.id, to: to.id, points: [[from.x + from.w / 2, from.y + from.h], [to.x + to.w / 2, to.y]] });

/** Whether a line passes through a box, apart from where it begins and ends. */
export function crosses(line: Edge, box: Box): boolean {
  const steps = 200;
  for (let at = 1; at < line.points.length; at += 1) {
    const [x1, y1] = line.points[at - 1]!;
    const [x2, y2] = line.points[at]!;
    for (let i = 0; i <= steps; i += 1) {
      const x = x1 + ((x2 - x1) * i) / steps;
      const y = y1 + ((y2 - y1) * i) / steps;
      if (x > box.x + 1 && x < box.x + box.w - 1 && y > box.y + 1 && y < box.y + box.h - 1) return true;
    }
  }
  return false;
}

export interface RunWords {
  night: string;
  site: string;
  approval: string;
  /** The question that each deploy asks about the night: the gate between the two frames. */
  gate: string;
}

/** Breaks a text into lines of at most `most` characters, at spaces. */
export function wrap(text: string, most: number): string[] {
  const lines: string[] = [];
  for (const word of text.split(" ")) {
    const last = lines.at(-1);
    if (last !== undefined && `${last} ${word}`.length <= most) lines[lines.length - 1] = `${last} ${word}`;
    else if (word.length > most) throw new Error(`the word ${word} does not fit a line`);
    else lines.push(word);
  }
  return lines;
}

/** The width of a character of the proportional font at the size of titles and notes, generously. */
const SANS = 7.2;

/**
 * A2, the site's run and the night: the jobs of both workflows with their needs, which ones a person approves, and the gate
 * between them: a deploy changes a cloud only after a green night by the clock. Its rows come from the needs.
 */
export function runPlan(night: Job[], nightDepth: Map<string, number>, site: Job[], siteDepth: Map<string, number>, clouds: string[], approves: (job: Job) => boolean, words: RunWords): Plan {
  const inner = WIDTH - 2 * PAD - 2 * GAP;
  const frames: Frame[] = [];
  const boxes: Box[] = [];
  const edges: Edge[] = [];
  let y = 0;
  // The site's frame keeps a channel on its right for the gate's lines, so that they run beside the boxes and not on the border.
  const CHANNEL = 14;
  const frame = (title: string, file: string, jobs: Job[], depth: Map<string, number>, channel = 0) => {
    if (!fits(title, WIDTH - 2 * PAD - 2 * GAP, SANS)) throw new Error(`the title ${title} does not fit`);
    const placed = place(jobs, depth, clouds, y + 44, PAD + GAP, inner - channel, (job) => (approves(job) ? words.approval : undefined), approves);
    const bottom = Math.max(...placed.map((box) => box.y + box.h)) + GAP + 4;
    frames.push({ x: PAD, y, w: WIDTH - 2 * PAD, h: bottom - y, title, file });
    boxes.push(...placed);
    for (const job of jobs) for (const need of job.needs) edges.push(edge(placed.find((box) => box.id === need)!, placed.find((box) => box.id === job.id)!));
    y = bottom;
    return placed;
  };
  frame(words.night, "nightly-destroy.yml", night, nightDepth);
  // The gate, between the two frames: what each deploy asks about the night before it changes a cloud.
  const lines = wrap(words.gate, Math.floor((WIDTH - 2 * PAD - 2 * GAP) / SANS));
  const gate: Frame = { x: PAD, y: y + 12, w: WIDTH - 2 * PAD, h: lines.length * LINE + 10, lines };
  y = gate.y + gate.h + 12;
  const placed = frame(words.site, "site.yml", site, siteDepth, CHANNEL);
  // A dashed line from the gate to each deploy: down the frame's right margin, where no box stands, and into the deploy's side.
  const margin = WIDTH - PAD - GAP - CHANNEL / 2;
  for (const box of placed.filter((one) => site.find((job) => job.id === one.id)!.deploys)) {
    const mid = box.y + box.h / 2;
    edges.push({ from: "gate", to: box.id, points: [[margin, gate.y + gate.h], [margin, mid], [box.x + box.w, mid]], dashed: true });
  }
  for (const line of edges) for (const box of boxes) if (box.id !== line.from && box.id !== line.to && crosses(line, box)) throw new Error(`the line from ${line.from} to ${line.to} crosses ${box.id}`);
  return { width: WIDTH, height: y + 2, frames: [...frames, gate], boxes, edges };
}

export interface AloneWords {
  /** The band of jobs that use no cloud. */
  none: string;
  state: (backend: string) => string;
}
export interface Chip {
  x: number;
  y: number;
  w: number;
  text: string;
  kind: "job" | "stack" | "state";
}
export interface Band {
  id: string;
  y: number;
  h: number;
  title: string;
  chips: Chip[];
}
export interface AlonePlan {
  width: number;
  height: number;
  bands: Band[];
}

const CHIP = 22;
/** The same at a chip's 12 pixels. */
const SMALL = 7.8;

/**
 * A5, each cloud stands alone: one band for each cloud, with the place of its state, its stacks and the jobs that use its
 * secrets, and one band for the jobs that use none. Nothing joins two bands, because nothing does.
 */
export function alonePlan(bands: { id: string; title: string; state: string[]; stacks: string[]; jobs: string[] }[], words: AloneWords): AlonePlan {
  const out: Band[] = [];
  let y = 0;
  const inner = WIDTH - 2 * PAD - 2 * GAP;
  for (const band of bands) {
    const chips: Chip[] = [];
    let x = 0;
    let line = 0;
    const put = (text: string, kind: Chip["kind"]) => {
      const w = Math.ceil(text.length * SMALL + 16);
      if (w > inner) throw new Error(`${text} does not fit a band`);
      if (x > 0 && x + w > inner) {
        x = 0;
        line += 1;
      }
      chips.push({ x: PAD + GAP + x, y: y + 30 + line * (CHIP + 6), w, text, kind });
      x += w + 6;
    };
    for (const one of band.state) put(words.state(one), "state");
    for (const one of band.stacks) put(one, "stack");
    for (const one of band.jobs) put(one, "job");
    const h = 30 + (line + 1) * (CHIP + 6) + 4;
    out.push({ id: band.id, y, h, title: band.title, chips });
    y += h + GAP;
  }
  return { width: WIDTH, height: y, bands: out };
}
