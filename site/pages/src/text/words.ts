// The site's words in its three languages, as they are printed. The one place that reads the files of the languages, so that
// the pages and the script of /live/ set French the same way.
import { en } from "./en.ts";
import { es } from "./es.ts";
import { fr } from "./fr.ts";
import type { Lang, SiteWords } from "./types.ts";
import { typeset } from "./typeset.ts";

export const WORDS = typeset<Record<Lang, SiteWords>>({ en, es, fr });
