import list from "../../../packages/core/data/clouds.json";
import { names, type Cloud } from "./stage.ts";
import type { Lang } from "./types.ts";

/** One more line in that list, and every page names one cloud more. */
export const CLOUDS: Cloud[] = list.clouds;

/** Their names as a sentence has them, in the language of the page. */
export const named = (ids: string[], lang: Lang): string => names(ids, CLOUDS, lang);
/** All that count. */
export const everyCloud = (lang: Lang, clouds = CLOUDS): string => names(clouds.filter((cloud) => cloud.counts).map((cloud) => cloud.id), clouds, lang);
