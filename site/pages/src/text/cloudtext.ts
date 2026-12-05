import { CLOUDS } from "./clouds.ts";
import type { Cloud } from "./stage.ts";

/** A piece of a sentence; a cloud's name carries its cloud, so the page can say it in that cloud's colour (colours B). */
export interface Piece {
  text: string;
  cloud?: string;
}

/**
 * The same text in pieces, each cloud's name of clouds.json a piece of its own. Only a whole name counts: not one inside a
 * word, a path or an address (aws/live.tf, aws.amazon.com). Joined, the pieces are the text, letter for letter.
 */
export function cloudPieces(text: string, clouds: Cloud[] = CLOUDS): Piece[] {
  const byName = new Map(clouds.map((cloud) => [cloud.name, cloud.id]));
  const escaped = clouds.map(({ name }) => name).toSorted((a, b) => b.length - a.length).map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(?<![\\p{L}\\d/._-])(?:${escaped.join("|")})(?![\\p{L}\\d/_-]|\\.[\\p{L}\\d])`, "gu");
  const pieces: Piece[] = [];
  let at = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > at) pieces.push({ text: text.slice(at, match.index) });
    pieces.push({ text: match[0], cloud: byName.get(match[0])! });
    at = match.index + match[0].length;
  }
  if (at < text.length) pieces.push({ text: text.slice(at) });
  return pieces;
}
