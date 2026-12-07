import domain from "../../../packages/core/data/domain.json";
import type { Lang, Text } from "./types.ts";
import { typeset } from "./typeset.ts";

/** The owner's domain, from domain.json, which a test keeps the same as the dns stack's names.json. */
export const DOMAIN: string = domain.domain;

/** Each copy's own name under the domain, by cloud. A cloud without one in domain.json has none. */
export const NAMES: Record<string, string> = Object.fromEntries(Object.entries(domain.copies).map(([id, label]) => [id, `${label}.${domain.domain}`]));

/** The address that the pages name as their own, once the domain itself serves the site. Not before: it would point at nothing. */
export function canonical(front: boolean, path: string): string | undefined {
  return front ? `https://${DOMAIN}${path}` : undefined;
}
export const FRONT: boolean = domain.front;

/**
 * The ways of sending visitors to a copy that answers, as they were compared before the front door was chosen. Prices in USD a
 * month, read on 6 December 2026 on each provider's public page of prices, not from a bill: for about 100,000 lookups a month and
 * a health check over HTTPS of each copy. The arithmetic is the dns part's (bootstrap's notes); "about" where it adds up parts.
 */
export interface Way {
  way: Text;
  /** USD a month. */
  month: number;
  /** "about" where it adds up parts, "from" where only the lowest price was found. */
  price?: "about" | "from";
  fits: Text;
  /** Which of the three steps of the front door it is, if it was chosen. */
  step?: 1 | 2 | 3;
  source?: string;
}

const ON_A_CLOUD: Text = {
  en: "Yes, but the front door would then stand on one of the clouds that it is meant to survive.",
  es: "Sí, pero la entrada dependería entonces de una de las nubes a las que debe sobrevivir.",
  fr: "Oui, mais l'entrée dépendrait alors d'un des clouds auxquels elle doit survivre.",
};

export const WAYS = typeset<Way[]>([
  {
    step: 1, month: 0, source: "https://www.cloudflare.com/plans/",
    way: { en: "Cloudflare in front of one copy, free plan", es: "Cloudflare delante de una copia, plan gratuito", fr: "Cloudflare devant une copie, offre gratuite" },
    fits: {
      en: "Yes. It caches, and can hold back bots and limit how often one address asks, but it sends every visitor to the same copy.",
      es: "Sí. Guarda en caché, y puede frenar bots y limitar cuántas veces pregunta una misma dirección, pero manda a todos los visitantes a la misma copia.",
      fr: "Oui. Il met en cache, et peut freiner les robots et limiter la fréquence des demandes d'une même adresse, mais il envoie tous les visiteurs vers la même copie.",
    },
  },
  {
    step: 2, month: 5, price: "from", source: "https://developers.cloudflare.com/load-balancing/reference/limitations/",
    way: { en: "Cloudflare's load balancer between copies", es: "El balanceador de carga de Cloudflare entre copias", fr: "L'équilibreur de charge de Cloudflare entre les copies" },
    fits: {
      en: "Yes, and it keeps the front door off the clouds that it is meant to survive. The price of more than the first copies was not found.",
      es: "Sí, y deja la entrada fuera de las nubes a las que debe sobrevivir. No se encontró el precio de más copias que las primeras.",
      fr: "Oui, et il garde l'entrée hors des clouds auxquels elle doit survivre. Le prix de copies au-delà des premières n'a pas été trouvé.",
    },
  },
  {
    month: 8.8, price: "about", source: "https://aws.amazon.com/route53/pricing/",
    way: { en: "Route 53 with health checks", es: "Route 53 con comprobaciones de estado", fr: "Route 53 avec des contrôles d'état" },
    fits: ON_A_CLOUD,
  },
  {
    month: 8.2, price: "about", source: "https://prices.azure.com/api/retail/prices",
    way: { en: "Azure DNS with Traffic Manager", es: "Azure DNS con Traffic Manager", fr: "Azure DNS avec Traffic Manager" },
    fits: ON_A_CLOUD,
  },
  {
    month: 12.2, price: "about", source: "https://cloud.google.com/dns/docs/routing-policies-overview",
    way: { en: "Google Cloud DNS with a routing policy", es: "Google Cloud DNS con una política de enrutamiento", fr: "Google Cloud DNS avec une politique de routage" },
    fits: {
      en: "No. Its health-checked routing takes only addresses, and the copies are names.",
      es: "No. Su enrutamiento con comprobación de estado solo acepta direcciones, y las copias son nombres.",
      fr: "Non. Son routage avec contrôle d'état n'accepte que des adresses, et les copies sont des noms.",
    },
  },
  {
    month: 0, source: "https://docs.github.com/actions/writing-workflows/choosing-when-your-workflow-runs/events-that-trigger-workflows#schedule",
    way: { en: "A job on GitHub's clock that switches by itself", es: "Una tarea con el reloj de GitHub que cambia sola", fr: "Une tâche sur l'horloge de GitHub qui bascule toute seule" },
    fits: {
      en: "No. GitHub may start it late or drop it, and then there is no failover, and no word of it.",
      es: "No. GitHub puede arrancarla tarde o saltársela, y entonces no hay conmutación, ni aviso de ello.",
      fr: "Non. GitHub peut la lancer en retard ou la sauter, et alors il n'y a pas de bascule, ni d'avertissement.",
    },
  },
  {
    step: 3, month: 0, source: "https://developers.cloudflare.com/workers/platform/pricing/",
    way: { en: "The switch by hand: one setting, one approved run", es: "El cambio a mano: un ajuste, una ejecución aprobada", fr: "La bascule à la main : un réglage, une exécution approuvée" },
    fits: {
      en: "Yes, as the last resort. It is as quick as the person who makes it, and it never happens by itself. To reach the copy on Azure it goes through a Cloudflare Worker: free for 100,000 requests a day, after which visitors get errors, never a bill.",
      es: "Sí, como último recurso. Es tan rápido como la persona que lo hace, y nunca ocurre por sí solo. Para llegar a la copia en Azure pasa por un Worker de Cloudflare: gratis hasta 100.000 peticiones al día, después los visitantes reciben errores, nunca una factura.",
      fr: "Oui, en dernier recours. Elle est aussi rapide que la personne qui la fait, et n'arrive jamais d'elle-même. Pour atteindre la copie sur Azure, elle passe par un Worker de Cloudflare : gratuit jusqu'à 100 000 requêtes par jour, après quoi les visiteurs reçoivent des erreurs, jamais une facture.",
    },
  },
]);

/** A price as the table shows it, in the page's language. */
export function price({ month, price }: Way, lang: Lang): string {
  const number = new Intl.NumberFormat(lang === "en" ? "en-GB" : lang, { maximumFractionDigits: 1 }).format(month);
  return price === "about" ? `≈ ${number}` : price === "from" ? `≥ ${number}` : number;
}
