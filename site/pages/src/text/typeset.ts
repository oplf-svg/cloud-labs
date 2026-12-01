import type { Lang } from "./types.ts";

// French is typed with the signs of a keyboard, and set here as it is printed: a curly apostrophe, and a space that does not
// break before : ; ? ! % and inside « ».
const french = (text: string): string =>
  text
    .replace(/(?<=\p{L})'(?=[\p{L}\d«])/gu, "’")
    .replace(/ (?=[:;?!»%])/g, "\u00A0")
    .replace(/(?<=«) /g, "\u00A0");

/** Every text in a value, also what its functions answer. */
function every(value: unknown): unknown {
  if (typeof value === "string") return french(value);
  if (typeof value === "function") return (...given: unknown[]) => every(value(...given));
  if (Array.isArray(value)) return value.map((item) => every(item));
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, every(item)]));
  return value;
}

/** Texts in every language, with their French as it is printed. Everything else stays as it is. */
export function typeset<T>(value: T): T {
  if (Array.isArray(value)) return value.map((item) => typeset(item)) as T;
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, key === "fr" ? every(item) : typeset(item)])) as T;
  return value;
}

/** Between two texts that a page puts together. */
export const colon = (lang: Lang): string => (lang === "fr" ? "\u00A0: " : ": ");
