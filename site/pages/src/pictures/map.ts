// A3, what lives on each cloud: one map for each cloud, of every resource that its Terraform code declares. A frame for each
// stack, a band for each kind, a box for each resource, and in it the resources that belong to it. Laid out here, from the data
// alone; the page turns it into SVG. 288 wide, as the other pictures, so no text is smaller than 12 pixels.
import { WIDTH } from "./draw.ts";
import { kindOf, type Kind, type Resource } from "./resources.ts";

export const KIND_ORDER: Kind[] = ["storage", "site", "app", "access", "watch", "other"];
/** Characters of the monospaced font at 12 pixels, with room to spare (0.632 of its size, measured). */
const MONO = 7.8;
/** Of the proportional font, generously. */
const SANS = 7.0;
const LINE = 16;
const PAD = 4;
const GAP = 6;

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
  kind: "stack" | "band" | "box" | "trust";
  /** The resource that a box stands for (stack/type.name); the resources of its parts. */
  key?: string;
  parts?: string[];
}
export interface Line {
  x: number;
  y: number;
  text: string;
  style: "title" | "code" | "setting" | "part" | "note";
}
export interface Sheet {
  width: number;
  height: number;
  rects: Rect[];
  lines: Line[];
}

/** Breaks a text into lines of at most `most` characters: at spaces, or for code also after _ . / and before =. */
export function breakLines(text: string, most: number, code: boolean): string[] {
  const pieces = code ? text.split(/(?<=[_./ ])|(?= = )/) : text.split(/(?<= )/);
  const lines: string[] = [];
  for (const piece of pieces) {
    const last = lines.at(-1);
    if (last !== undefined && (last + piece).trimEnd().length <= most) lines[lines.length - 1] = last + piece;
    else {
      // A piece longer than a line is cut where it must.
      for (let at = 0; at < piece.length; at += most) lines.push(piece.slice(at, at + most));
    }
  }
  return lines.map((line) => line.trimEnd()).filter(Boolean);
}

export interface MapWords {
  kind: Record<Kind, string>;
  /** Under a stack's folder: what the night does with it, by stacks.json, or that it is not there. */
  night: (stack: string) => string;
  /** The box of who may sign in as the identities, with one line for each tier. */
  trust: string;
  tier: (tier: string, environment: string, approved: boolean) => string;
}

/** One cloud's map. `trust` is shown in each bootstrap's band of identities: the tiers and the GitHub environment of each. */
export function mapSheet(resources: Resource[], stacks: string[], trust: { tier: string; environment: string; approved: boolean }[], words: MapWords): Sheet {
  const rects: Rect[] = [];
  const lines: Line[] = [];
  let y = 0;
  const stackX = PAD;
  const stackW = WIDTH - 2 * PAD;
  const bandX = stackX + GAP;
  const bandW = stackW - 2 * GAP;
  const boxX = bandX + GAP;
  const boxW = bandW - 2 * GAP;
  const text = (most: number, x: number, said: string, style: Line["style"], code: boolean) => {
    for (const one of breakLines(said, most, code)) {
      lines.push({ x, y: y + 12, text: one, style });
      y += LINE;
    }
  };
  const fitsBox = Math.floor((boxW - 16) / MONO);
  for (const stack of stacks) {
    const own = resources.filter((one) => one.stack === stack);
    const top = y;
    y += 8;
    text(Math.floor((stackW - 16) / MONO), stackX + 8, stack, "code", true);
    text(Math.floor((stackW - 16) / SANS), stackX + 8, words.night(stack), "note", false);
    y += 4;
    for (const kind of KIND_ORDER) {
      const here = own.filter((one) => !one.parent && kindOf(one.type, one.service) === kind);
      const withTrust = kind === "access" && stack.startsWith("bootstrap/") && trust.length > 0;
      if (here.length === 0 && !withTrust) continue;
      const bandTop = y;
      y += 6;
      text(Math.floor((bandW - 16) / SANS), bandX + 8, words.kind[kind], "title", false);
      if (withTrust) {
        const boxTop = y;
        y += 6;
        text(Math.floor((boxW - 16) / SANS), boxX + 8, words.trust, "title", false);
        for (const one of trust) text(Math.floor((boxW - 24) / SANS), boxX + 16, words.tier(one.tier, one.environment, one.approved), "note", false);
        y += 6;
        rects.push({ x: boxX, y: boxTop, w: boxW, h: y - boxTop, kind: "trust" });
        y += GAP;
      }
      for (const one of here) {
        const boxTop = y;
        y += 6;
        text(fitsBox, boxX + 8, `${one.type}.${one.name}`, "code", true);
        if (one.many) text(fitsBox - 2, boxX + 16, one.many, "setting", true);
        for (const setting of one.settings) text(fitsBox - 2, boxX + 16, setting, "setting", true);
        const parts = own.filter((other) => other.parent === `${one.type}.${one.name}`);
        for (const part of parts) {
          text(fitsBox - 2, boxX + 16, `${part.type}.${part.name}`, "part", true);
          if (part.many) text(fitsBox - 4, boxX + 24, part.many, "setting", true);
          for (const setting of part.settings) text(fitsBox - 4, boxX + 24, setting, "setting", true);
        }
        y += 6;
        rects.push({ x: boxX, y: boxTop, w: boxW, h: y - boxTop, kind: "box", key: `${stack}/${one.type}.${one.name}`, parts: parts.map((part) => `${stack}/${part.type}.${part.name}`) });
        y += GAP;
      }
      rects.push({ x: bandX, y: bandTop, w: bandW, h: y - bandTop, kind: "band" });
      y += GAP;
    }
    rects.push({ x: stackX, y: top, w: stackW, h: y - top, kind: "stack" });
    y += GAP * 2;
  }
  // Boxes first in the file would be covered by their bands: frames are drawn from the outside in.
  const order = { stack: 0, band: 1, trust: 2, box: 2 } as const;
  return { width: WIDTH, height: y, rects: rects.toSorted((a, b) => order[a.kind] - order[b.kind]), lines };
}
