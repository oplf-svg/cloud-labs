// The rows of /at-a-glance/: what runs now, each skill with where it is proven, and what is being built. Every link leads to
// something that exists: a test holds the files of this repo to it, and the pages of this site to their anchors. Pages of this
// site start with a slash and get the language of the page; everything else is a full address.
import deploys from "../../../packages/core/data/deploys.json";
import receivers from "../../../packages/core/data/receivers.json";
import { CLOUDS as NAMED } from "./clouds.ts";
import type { Link, Text } from "./types.ts";
import { typeset } from "./typeset.ts";

const LABS = "https://github.com/oplf-svg/cloud-labs";
const file = (path: string) => `${LABS}/blob/main/${path}`;
const folder = (path: string) => `${LABS}/tree/main/${path}`;
const pull = (n: number) => `${LABS}/pull/${n}`;
// At its commit and not at main, as the claims do: nothing here can see whether a file in another repository is still there.
const PLATFORM = "https://github.com/oplf-svg/webhook-platform";
const PLATFORM_AT = "f3f746c956f6e000eba5a3566b6a313f5989f03d";
const platform = (path: string) => `${PLATFORM}/blob/${PLATFORM_AT}/${path}`;

/** A name, the same in every language. */
const same = (name: string): Text => ({ en: name, es: name, fr: name });
const named = (href: string, name: string, cloud?: Cloud): Link => ({ href, text: same(name), ...(cloud ? { cloud } : {}) });
const claim = (id: string, text: Text = { en: "The claim, on the page of proof", es: "La afirmación, en la página de evidencias", fr: "L'affirmation, sur la page des preuves" }): Link => ({ href: `/proof/#${id}`, text });

type Cloud = "aws" | "azure" | "gcp";
const CLOUDS: Cloud[] = ["aws", "azure", "gcp"];
/** The newest deploy names the addresses of every copy. */
const newest = deploys.runs.toSorted((a, b) => a.date.localeCompare(b.date)).at(-1)!;
export const COPIES: { cloud: Cloud; host: string }[] = CLOUDS.map((cloud) => ({ cloud, host: (newest.hosts as Record<string, string>)[cloud]! }));
export const RECEIVERS = receivers as Record<Cloud, string>;

const cloudName = (cloud: Cloud) => NAMED.find(({ id }) => id === cloud)!.name;
/** A link named in words, never by its address: the address is what a reader sees on hover. */
const where = (href: string, cloud: Cloud, words: (name: string) => Text): Link => ({ href, text: words(cloudName(cloud)), cloud });
const copy = (name: string): Text => ({ en: `The copy on ${name}`, es: `La copia en ${name}`, fr: `La copie sur ${name}` });
const livePage = (name: string): Text => ({ en: `/live/ on ${name}`, es: `/live/ en ${name}`, fr: `/live/ sur ${name}` });
const receiverOn = (name: string): Text => ({ en: `The receiver on ${name}`, es: `El receptor en ${name}`, fr: `Le récepteur sur ${name}` });

export interface Live {
  id: string;
  what: Text;
  check: Text;
  limit?: Text;
  links: Link[];
}

export const LIVE: Live[] = typeset<Live[]>([
  {
    id: "copies",
    what: {
      en: "This site, built once and served from a copy in each cloud: by CloudFront, by Static Web Apps and by Firebase Hosting.",
      es: "Este sitio, construido una vez y servido desde una copia en cada nube: por CloudFront, por Static Web Apps y por Firebase Hosting.",
      fr: "Ce site, construit une fois et servi depuis une copie dans chaque cloud : par CloudFront, par Static Web Apps et par Firebase Hosting.",
    },
    check: {
      en: "Open all three. Each deploy asks its copy's addresses as a visitor would, and keeps the answers on the page of proof.",
      es: "Abre las tres. Cada despliegue pregunta a las direcciones de su copia como lo haría un visitante, y guarda las respuestas en la página de evidencias.",
      fr: "Ouvrez les trois. Chaque déploiement interroge les adresses de sa copie comme le ferait un visiteur, et garde les réponses sur la page des preuves.",
    },
    links: [...COPIES.map(({ cloud, host }) => where(`https://${host}/`, cloud, copy)), claim("same-bytes")],
  },
  {
    id: "live",
    what: {
      en: "/live/: real runs of cloud-labs, sent by GitHub as signed webhooks. Each copy asks only its own cloud's receiver, and GitHub when that one does not answer.",
      es: "/live/: ejecuciones reales de cloud-labs, enviadas por GitHub como webhooks firmados. Cada copia pregunta solo al receptor de su propia nube, y a GitHub cuando ese no responde.",
      fr: "/live/ : de vraies exécutions de cloud-labs, envoyées par GitHub comme webhooks signés. Chaque copie interroge seulement le récepteur de son propre cloud, et GitHub quand celui-ci ne répond pas.",
    },
    check: {
      en: "Under its table, the page says where its data came from.",
      es: "Bajo su tabla, la página dice de dónde vienen sus datos.",
      fr: "Sous son tableau, la page dit d'où viennent ses données.",
    },
    limit: {
      en: "Each receiver knows only the runs that its own cloud heard while it was on.",
      es: "Cada receptor conoce solo las ejecuciones que su propia nube oyó mientras estaba encendida.",
      fr: "Chaque récepteur ne connaît que les exécutions que son propre cloud a entendues pendant qu'il était allumé.",
    },
    links: COPIES.map(({ cloud, host }) => where(`https://${host}/live/`, cloud, livePage)),
  },
  {
    id: "receivers",
    what: {
      en: "A receiver in each cloud: one container on Container Apps with PostgreSQL, a Lambda function with DynamoDB, and a Cloud Run service with Firestore.",
      es: "Un receptor en cada nube: un contenedor en Container Apps con PostgreSQL, una función Lambda con DynamoDB, y un servicio de Cloud Run con Firestore.",
      fr: "Un récepteur dans chaque cloud : un conteneur sur Container Apps avec PostgreSQL, une fonction Lambda avec DynamoDB, et un service Cloud Run avec Firestore.",
    },
    check: {
      en: "Each gives its runs as JSON: open /live.json on any of them.",
      es: "Cada uno da sus ejecuciones en JSON: abre /live.json en cualquiera de ellos.",
      fr: "Chacun donne ses exécutions en JSON : ouvrez /live.json sur n'importe lequel.",
    },
    links: (["azure", "aws", "gcp"] as const).map((cloud) => where(`${RECEIVERS[cloud]}/live.json`, cloud, receiverOn)),
  },
]);

export interface Skill {
  id: string;
  skill: Text;
  done: Text;
  /** Where the proof stops short. */
  limit?: Text;
  evidence: Link[];
}

export const SKILLS: Skill[] = typeset<Skill[]>([
  {
    id: "iac",
    skill: { en: "Infrastructure as code, cloud by cloud", es: "Infraestructura como código, nube por nube", fr: "L'infrastructure en code, cloud par cloud" },
    done: {
      en: "Every cloud is made from Terraform, with tests of its own. GitHub signs in to each with short-lived tokens (OIDC), without a stored key.",
      es: "Cada nube se crea desde Terraform, con pruebas propias. GitHub inicia sesión en cada una con tokens de corta vida (OIDC), sin ninguna clave guardada.",
      fr: "Chaque cloud est créé depuis Terraform, avec ses propres tests. GitHub se connecte à chacun avec des jetons de courte durée (OIDC), sans clé stockée.",
    },
    limit: {
      en: "On Google Cloud, not yet with the identity that deploys.",
      es: "En Google Cloud, todavía no con la identidad que despliega.",
      fr: "Sur Google Cloud, pas encore avec l'identité qui déploie.",
    },
    evidence: [named(folder("bootstrap"), "bootstrap/"), named(file(".github/workflows/sign-in.yml"), "sign-in.yml"), claim("no-keys")],
  },
  {
    id: "delivery",
    skill: { en: "CI/CD with a preview before each deploy", es: "CI/CD con una vista previa antes de cada despliegue", fr: "CI/CD avec un aperçu avant chaque déploiement" },
    done: {
      en: "Before a deploy, a preview (the Terraform plan) shows what would change. The site and Google's receiver then wait for an approval; the receivers with an undo start by themselves after a merge, while the undo is on. A deploy stops if main has moved on, and a newer push cancels older runs whose deploy has not begun.",
      es: "Antes de un despliegue, una vista previa (el plan de Terraform) muestra qué cambiaría. El sitio y el receptor de Google esperan después una aprobación; los receptores con marcha atrás empiezan solos tras una fusión, mientras la marcha atrás está activada. Un despliegue se detiene si main ha avanzado, y un push más nuevo cancela las ejecuciones anteriores cuyo despliegue no ha empezado.",
      fr: "Avant un déploiement, un aperçu (le plan Terraform) montre ce qui changerait. Le site et le récepteur de Google attendent ensuite une approbation ; les récepteurs dotés d'un retour en arrière démarrent seuls après une fusion, tant que le retour en arrière est activé. Un déploiement s'arrête si main a avancé, et un push plus récent annule les exécutions plus anciennes dont le déploiement n'a pas commencé.",
    },
    evidence: [
      named(file(".github/workflows/site.yml"), "site.yml"),
      named(file("site/deploy/deploy.py"), "deploy.py"),
      named(pull(52), "cloud-labs #52"),
      { href: `${LABS}/actions/runs/47215119264`, text: { en: "Run 87, which cancelled run 85", es: "La ejecución 87, que canceló la 85", fr: "L'exécution 87, qui a annulé la 85" } },
      claim("only-what-was-seen"),
      claim("newer", { en: "The claim on newer pushes", es: "La afirmación sobre los push nuevos", fr: "L'affirmation sur les nouveaux push" }),
    ],
  },
  {
    id: "supply",
    skill: { en: "Supply chain", es: "Cadena de suministro", fr: "Chaîne d'approvisionnement" },
    done: {
      en: "webhook-platform's image is built once for each commit on main and signed, with how it was built (SLSA provenance) and what is in it (an SBOM). This site's packages are pinned and asked about at OSV: the advisories accepted as risks went from 25 to 0.",
      es: "La imagen de webhook-platform se construye una vez por cada commit en main y se firma, con cómo se construyó (procedencia SLSA) y qué contiene (un SBOM). Los paquetes de este sitio están fijados y se consultan en OSV: los avisos aceptados como riesgo pasaron de 25 a 0.",
      fr: "L'image de webhook-platform est construite une fois pour chaque commit sur main et signée, avec la façon dont elle a été construite (provenance SLSA) et ce qu'elle contient (un SBOM). Les paquets de ce site sont épinglés et soumis à OSV : les avis acceptés comme risques sont passés de 25 à 0.",
    },
    evidence: [named(platform(".github/workflows/image.yml"), "image.yml"), named(pull(49), "cloud-labs #49"), named(file("site/scripts/ask-osv.mjs"), "ask-osv.mjs"), claim("pinned"), claim("advisories", { en: "The claim on advisories", es: "La afirmación sobre los avisos", fr: "L'affirmation sur les alertes" })],
  },
  {
    id: "backend",
    skill: { en: "Backend in C# and PostgreSQL", es: "Backend en C# y PostgreSQL", fr: "Backend en C# et PostgreSQL" },
    done: {
      en: "Signed webhooks, each handled exactly once, while tests kill every part at every step. Forged events are refused.",
      es: "Webhooks firmados, cada uno procesado exactamente una vez, mientras las pruebas matan cada parte en cada paso. Los eventos falsificados se rechazan.",
      fr: "Des webhooks signés, chacun traité exactement une fois, pendant que les tests tuent chaque partie à chaque étape. Les événements falsifiés sont refusés.",
    },
    limit: {
      en: "Exactly once holds within its own database. Attacks on it, rehearsed in public, are still to come.",
      es: "Exactamente una vez vale dentro de su propia base de datos. Los ataques contra él, ensayados en público, aún están por venir.",
      fr: "Exactement une fois vaut dans sa propre base de données. Les essais d'attaque en public sont encore à venir.",
    },
    evidence: [named(platform("README.md"), "webhook-platform"), named(platform("crash/test_storm.py"), "test_storm.py"), claim("once")],
  },
  {
    id: "stop",
    skill: { en: "Reliability: a stop that was rehearsed", es: "Fiabilidad: una parada ensayada", fr: "Fiabilité : un arrêt essayé" },
    done: {
      en: "The live feed stops itself after 50,000 requests in five minutes. Rehearsed in each cloud where it runs, and it stopped in each.",
      es: "El feed en directo se detiene solo tras 50 000 peticiones en cinco minutos. Ensayado en cada nube donde funciona, y en cada una se detuvo.",
      fr: "Le flux en direct s'arrête de lui-même après 50 000 requêtes en cinq minutes. Essayé dans chaque cloud où il tourne, et il s'est arrêté dans chacun.",
    },
    limit: {
      en: "On AWS the first rehearsal found two missing permissions. They were fixed, and the next one stopped.",
      es: "En AWS el primer ensayo encontró dos permisos que faltaban. Se corrigieron, y el siguiente se detuvo.",
      fr: "Sur AWS, le premier essai a trouvé deux permissions manquantes. Elles ont été corrigées, et le suivant s'est arrêté.",
    },
    evidence: [named(pull(42), "cloud-labs #42"), named(pull(43), "cloud-labs #43"), named(pull(45), "cloud-labs #45"), named(pull(46), "cloud-labs #46"), claim("no-runaway-bill")],
  },
  {
    id: "cost",
    skill: { en: "Cost", es: "Coste", fr: "Coût" },
    done: {
      en: "The Azure receiver went from two containers to one, with the API running the worker inside: from about 13.61 to about 5.72 USD a month while idle, by Microsoft's price list. Each live feed has a budget that mails the owners.",
      es: "El receptor de Azure pasó de dos contenedores a uno, con la API ejecutando el worker dentro: de unos 13,61 a unos 5,72 USD al mes en reposo, según la lista de precios de Microsoft. Cada feed en directo tiene un presupuesto que avisa por correo a los propietarios.",
      fr: "Le récepteur Azure est passé de deux conteneurs à un, l'API faisant tourner le worker à l'intérieur : d'environ 13,61 à environ 5,72 USD par mois au repos, selon la grille tarifaire de Microsoft. Chaque flux en direct a un budget qui prévient les propriétaires par courriel.",
    },
    limit: {
      en: "Expected from the price list, not yet measured on a bill.",
      es: "Esperado según la lista de precios, aún no medido en una factura.",
      fr: "Attendu d'après la grille tarifaire, pas encore mesuré sur une facture.",
    },
    evidence: [named(pull(50), "cloud-labs #50"), named(`${PLATFORM}/pull/8`, "webhook-platform #8"), named(file("live/README.md"), "live/README.md"), named(file("bootstrap/azure/live.tf"), "azure/live.tf"), named(file("bootstrap/aws/live.tf"), "aws/live.tf")],
  },
  {
    id: "frontend",
    skill: { en: "Frontend in React and Angular", es: "Frontend en React y Angular", fr: "Frontend en React et Angular" },
    done: {
      en: "The recorder on the home page is built twice, in React and in Angular, and behaves the same with a keyboard and with less motion. The site is in three languages, and axe looks at every page in light and in dark.",
      es: "El grabador de la página de inicio se construye dos veces, en React y en Angular, y se comporta igual con teclado y con menos movimiento. El sitio está en tres idiomas, y axe revisa cada página en claro y en oscuro.",
      fr: "L'enregistreur de la page d'accueil est construit deux fois, en React et en Angular, et se comporte de même au clavier et avec moins de mouvement. Le site est en trois langues, et axe examine chaque page en clair et en sombre.",
    },
    evidence: [named(folder("site/packages"), "site/packages/"), named(file("site/e2e/pages.spec.ts"), "pages.spec.ts"), claim("two-builds")],
  },
  {
    id: "hygiene",
    skill: { en: "Security hygiene", es: "Higiene de seguridad", fr: "Hygiène de sécurité" },
    done: {
      en: "Every pull request is searched for private terms, and its log never shows them. Each copy of the site has its own content security policy, and each receiver answers only its own copy: a browser on the other copy is refused.",
      es: "Cada pull request se revisa en busca de términos privados, y su registro nunca los muestra. Cada copia del sitio tiene su propia política de seguridad de contenido, y cada receptor responde solo a su propia copia: un navegador en la otra copia es rechazado.",
      fr: "Chaque pull request est fouillée à la recherche de termes privés, et son journal ne les montre jamais. Chaque copie du site a sa propre politique de sécurité du contenu, et chaque récepteur ne répond qu'à sa propre copie : un navigateur sur l'autre copie est refusé.",
    },
    evidence: [named(file(".github/scripts/blocked_terms.py"), "blocked_terms.py"), named(file("site/e2e/copies.spec.ts"), "copies.spec.ts"), named(file("site/infra/aws/headers.js"), "headers.js"), named(file("site/deploy/staticwebapp.config.json"), "staticwebapp.config.json"), claim("blocked-terms")],
  },
]);

export interface Building {
  repo: string;
  what: Text;
}

export const BUILDING: Building[] = typeset<Building[]>([
  {
    repo: "k8s-platform-lab",
    what: {
      en: "A release on Kubernetes that rolls itself back, with the failed requests counted.",
      es: "Una versión en Kubernetes que se revierte sola, con las peticiones fallidas contadas.",
      fr: "Une version sur Kubernetes qui revient en arrière d'elle-même, avec les requêtes échouées comptées.",
    },
  },
  {
    repo: "ai-ops-agent",
    what: {
      en: "An incident agent that may only read. Its grader counts a cause only with its evidence: the grader stands, the agent is being built.",
      es: "Un agente de incidentes que solo puede leer. Su evaluador cuenta una causa solo con su evidencia: el evaluador ya está, el agente se está construyendo.",
      fr: "Un agent d'incidents qui ne peut que lire. Son correcteur ne compte une cause qu'avec sa preuve : le correcteur est là, l'agent est en construction.",
    },
  },
  {
    repo: "event-pipeline-lab",
    what: {
      en: "Totals by day that go back to the raw events, in Python, SQL and Kafka.",
      es: "Totales por día que se remontan a los eventos en bruto, en Python, SQL y Kafka.",
      fr: "Des totaux par jour qui remontent aux événements bruts, en Python, SQL et Kafka.",
    },
  },
]);
