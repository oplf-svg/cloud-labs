import { LATEST } from "./runs.ts";
import type { Claim, Link } from "./types.ts";
import { typeset } from "./typeset.ts";

const LABS = "https://github.com/oplf-svg/cloud-labs";
const file = (path: string) => `${LABS}/blob/main/${path}`;

const RUN: Link = { href: LATEST.url, text: { en: `Sign-in run ${LATEST.number}`, es: `Ejecución ${LATEST.number} del inicio de sesión`, fr: `Exécution ${LATEST.number} de la connexion` } };
const WORKFLOW: Link = { href: file(".github/workflows/sign-in.yml"), text: { en: "The workflow", es: "El workflow", fr: "Le workflow" } };
const SCRIPT: Link = { href: file("bootstrap/scripts/check_sign_in.py"), text: { en: "The test", es: "La prueba", fr: "Le test" } };
const RUN_TESTS: Link = { href: file("bootstrap/scripts/test_run.py"), text: { en: "Its tests", es: "Sus pruebas", fr: "Ses tests" } };
const NIGHT: Link = { href: `${LABS}/actions/workflows/nightly-destroy.yml`, text: { en: "The night runs", es: "Las ejecuciones nocturnas", fr: "Les exécutions de nuit" } };
const FILTER: Link = { href: file("site/scripts/import-runs.mjs"), text: { en: "The filter", es: "El filtro", fr: "Le filtre" } };
// At its commit and not at main, because nothing here can see whether a file in another repository is still there.
const ONCE = "https://github.com/oplf-svg/webhook-platform";
const ONCE_AT = "2905be4b28aae3ac840aff487f8283a0d6258fb6";
// The page of the workflow, because it lists every deploy. GitHub deletes a single run after 90 days.
const DEPLOYS: Link = { href: `${LABS}/actions/workflows/site.yml`, text: WORKFLOW.text };
/** A file that is named by its path, which is the same in every language. */
const path = (name: string): Link => ({ href: file(`site/${name}`), text: { en: name, es: name, fr: name } });
const tests = (path: string): Link => ({ href: file(path), text: { en: "The tests", es: "Las pruebas", fr: "Les tests" } });

export const CLAIMS = typeset<Claim[]>([
  {
    id: "no-keys", doors: ["cloud", "security"], project: "cloud-labs", holds: "clouds",
    seen: { kind: "sign-in", checks: ["sign in as (?:id-)?gha-[a-z0-9-]+-plan|sign in as the plan of [a-z0-9-]+"], got: "allowed" },
    claim: {
      en: "GitHub signs in to every cloud here without a stored cloud key.",
      es: "GitHub inicia sesión en cada nube que se usa aquí sin ninguna clave de nube guardada.",
      fr: "GitHub se connecte sans aucune clé de cloud stockée à chaque cloud utilisé ici.",
    },
    limit: {
      en: "Seen with one project, and on Google Cloud not yet with the identity that deploys. The other projects are set up, but have not signed in yet.",
      es: "Visto con un proyecto, y en Google Cloud todavía no con la identidad que despliega. Los demás proyectos están preparados, pero aún no han iniciado sesión.",
      fr: "Vu avec un projet, et sur Google Cloud pas encore avec l'identité qui déploie. Les autres projets sont prêts, mais ne se sont pas encore connectés.",
    },
    evidence: [RUN, NIGHT, WORKFLOW],
  },
  {
    id: "look-only", doors: ["cloud", "security", "agents"], project: "cloud-labs", holds: "clouds",
    seen: { kind: "sign-in", checks: ["create (?:a network|something)|prepare a deployment", "write its own state"], got: "denied" },
    claim: {
      en: "The read-only identity can look around in the clouds, but it cannot create anything or write state.",
      es: "La identidad de solo lectura puede mirar en las nubes, pero no puede crear nada ni escribir estado.",
      fr: "L'identité en lecture seule peut regarder dans les clouds, mais ne peut rien créer ni écrire d'état.",
    },
    limit: {
      en: "One kind of creation is tried on each cloud, not all of them.",
      es: "En cada nube se intenta un tipo de creación, no todos.",
      fr: "Un seul type de création est tenté sur chaque cloud, pas tous.",
    },
    evidence: [RUN, SCRIPT],
  },
  {
    id: "no-borrowing", doors: ["security", "cloud", "agents"], project: "cloud-labs", holds: "clouds",
    seen: { kind: "sign-in", checks: ["become gha-[a-z0-9-]+-apply|become a service account"], got: "denied" },
    claim: {
      en: "The read-only identity cannot borrow the one that deploys.",
      es: "La identidad de solo lectura no puede tomar prestada la que despliega.",
      fr: "L'identité en lecture seule ne peut pas emprunter celle qui déploie.",
    },
    limit: {
      en: "On Azure it does not know the other identities, so it cannot even try.",
      es: "En Azure no conoce las otras identidades, así que ni siquiera puede intentarlo.",
      fr: "Sur Azure, elle ne connaît pas les autres identités, donc elle ne peut même pas essayer.",
    },
    evidence: [RUN, SCRIPT],
  },
  {
    id: "early-yes", doors: ["cloud", "leadership", "agents"], project: "cloud-labs", holds: "clouds",
    claim: {
      en: "A yes typed before the question is on the screen approves nothing.",
      es: "Un sí escrito antes de que la pregunta esté en pantalla no aprueba nada.",
      fr: "Un oui tapé avant que la question soit à l'écran n'approuve rien.",
    },
    evidence: [{ href: `${LABS}/pull/5`, text: { en: "Pull request 5", es: "Pull request 5", fr: "Pull request 5" } }, RUN_TESTS],
  },
  {
    id: "expected-plan", doors: ["cloud", "leadership"], project: "cloud-labs", holds: "clouds",
    claim: {
      en: "The setup stops before it creates anything if its plan has an unexpected size or would delete something.",
      es: "La preparación se detiene antes de crear nada si su plan tiene un tamaño inesperado o borraría algo.",
      fr: "La mise en place s'arrête avant de créer quoi que ce soit si son plan a une taille inattendue ou supprimerait quelque chose.",
    },
    evidence: [{ href: file("bootstrap/scripts/run.sh"), text: { en: "The script", es: "El script", fr: "Le script" } }, RUN_TESTS],
  },
  {
    id: "only-what-was-seen", doors: ["cloud", "security", "agents", "leadership"], project: "cloud-labs", holds: "site",
    claim: {
      en: "A deploy does only what its look has shown, and stops if anything is different by then.",
      es: "Un despliegue hace solo lo que su vista previa mostró, y se detiene si en ese momento algo es distinto.",
      fr: "Un déploiement ne fait que ce que son aperçu a montré, et s'arrête si quelque chose est différent à ce moment-là.",
    },
    limit: {
      en: "Differences were tried against stand-ins for the clouds. In public it has stopped once, because no night run had succeeded yet.",
      es: "Se pusieron a prueba algunas diferencias, con sustitutos de las nubes. En público se detuvo una vez, porque todavía no había ninguna ejecución nocturna correcta.",
      fr: "Des différences ont été testées avec des doublures des clouds. En public, il s'est arrêté une fois, parce qu'aucune exécution de nuit n'avait encore réussi.",
    },
    evidence: [tests("site/deploy/test_deploy.py"), { href: `${LABS}/actions/runs/45454760453`, text: { en: "The run", es: "La ejecución", fr: "L'exécution" } }],
  },
  {
    id: "blocked-terms", doors: ["security", "leadership"], project: "cloud-labs", holds: "here",
    claim: {
      en: "Every pull request is searched for private terms, and its log never shows them.",
      es: "Cada pull request se revisa en busca de términos privados, y su registro nunca los muestra.",
      fr: "Chaque pull request est fouillée à la recherche de termes privés, et son journal ne les montre jamais.",
    },
    limit: {
      en: "It finds only the terms on a list, and a message typed into the merge box is not covered.",
      es: "Solo encuentra los términos de una lista, y no cubre un mensaje escrito en el cuadro de fusión.",
      fr: "Il ne trouve que les termes d'une liste, et ne couvre pas un message tapé dans la fenêtre de fusion.",
    },
    evidence: [
      { href: file(".github/scripts/blocked_terms.py"), text: { en: "The check", es: "La comprobación", fr: "Le contrôle" } },
      { href: file(".github/scripts/test_blocked_terms.py"), text: { en: "Its tests", es: "Sus pruebas", fr: "Ses tests" } },
    ],
  },
  {
    id: "two-builds", doors: ["frontend"], project: "cloud-labs", holds: "here",
    claim: {
      en: "The recorder behaves the same in React and in Angular, with a keyboard, with less motion and in three languages.",
      es: "El registrador se comporta igual en React y en Angular, con teclado, con menos movimiento y en tres idiomas.",
      fr: "L'enregistreur se comporte de la même façon en React et en Angular, au clavier, avec moins de mouvement et en trois langues.",
    },
    evidence: [tests("site/e2e/recorder.spec.ts")],
  },
  {
    id: "log-words", doors: ["agents", "security"], project: "cloud-labs", holds: "here",
    claim: {
      en: "Nothing written into a log can become text on this site, unless it is one of the test's own sentences.",
      es: "Nada escrito en un registro puede convertirse en texto de este sitio, salvo que sea una de las frases de la propia prueba.",
      fr: "Rien de ce qui est écrit dans un journal ne peut devenir du texte sur ce site, sauf une des phrases du test lui-même.",
    },
    evidence: [FILTER, tests("site/scripts/import-runs.test.mjs")],
  },
  {
    id: "same-for-machines", doors: ["agents", "frontend"], project: "cloud-labs", holds: "site",
    seen: { kind: "deploy", checks: ["\\d{1,4} addresses with the bytes that were built", "each with its own type"], got: "yes" },
    claim: {
      en: "What a machine reads on this site is what a person can see: no hidden text, no invisible characters, nothing from elsewhere.",
      es: "Lo que una máquina lee en este sitio es lo que una persona puede ver: sin texto oculto, sin caracteres invisibles, nada de otros sitios.",
      fr: "Ce qu'une machine lit sur ce site est ce qu'une personne peut voir : pas de texte caché, pas de caractères invisibles, rien qui vienne d'ailleurs.",
    },
    evidence: [tests("site/e2e/pages.spec.ts")],
  },
  {
    id: "same-bytes", doors: ["cloud", "security"], project: "cloud-labs", holds: "site",
    seen: { kind: "deploy", checks: ["\\d{1,4} addresses with the bytes that were built", "headers that protect visitors", "cookies"], got: "yes" },
    claim: {
      en: "Every copy of this site serves exactly the files that were built, with the same protection, and without cookies.",
      es: "Cada copia de este sitio sirve exactamente los archivos que se construyeron, con la misma protección y sin cookies.",
      fr: "Chaque copie de ce site sert exactement les fichiers qui ont été construits, avec la même protection et sans cookies.",
    },
    limit: {
      en: "Checked right after each deploy, from one place.",
      es: "Se comprueba justo después de cada despliegue, desde un solo lugar.",
      fr: "Contrôlée juste après chaque déploiement, depuis un seul endroit.",
    },
    evidence: [DEPLOYS, { href: file("site/deploy/deploy.py"), text: { en: "The check", es: "La comprobación", fr: "Le contrôle" } }, tests("site/deploy/test_deploy.py")],
  },
  {
    id: "pinned", doors: ["agents", "security"], project: "cloud-labs", holds: "here",
    claim: {
      en: "Every package this site is built from is pinned, has a fingerprint, and cannot run anything while it is installed.",
      es: "Cada paquete con el que se construye este sitio está fijado, tiene una huella y no puede ejecutar nada al instalarse.",
      fr: "Chaque paquet dont ce site est construit est figé, a une empreinte, et ne peut rien exécuter pendant son installation.",
    },
    evidence: [tests("site/scripts/packages.test.mjs")],
  },
  {
    id: "advisories", doors: ["security"], project: "cloud-labs", holds: "here",
    claim: {
      en: "No package of this site has a known advisory that nobody has looked at: OSV is asked before every build, and anything it names stops the build.",
      es: "Ningún paquete de este sitio tiene un aviso conocido que nadie haya mirado: se pregunta a OSV antes de cada construcción, y todo lo que nombra detiene la construcción.",
      fr: "Aucun paquet de ce site n'a d'alerte connue que personne n'a regardée : OSV est interrogé avant chaque construction, et tout ce qu'il nomme arrête la construction.",
    },
    limit: {
      en: "Only what OSV knows, and only the packages of this site. Since pull request 49 the list of what a person has looked at is empty: its 25 entries went with a tool that the build never ran.",
      es: "Solo lo que OSV conoce, y solo los paquetes de este sitio. Desde la pull request 49 la lista de lo que una persona ha mirado está vacía: sus 25 entradas se fueron con una herramienta que la construcción nunca ejecutaba.",
      fr: "Seulement ce qu'OSV connaît, et seulement les paquets de ce site. Depuis la pull request 49, la liste de ce qu'une personne a regardé est vide : ses 25 entrées sont parties avec un outil que la construction n'exécutait jamais.",
    },
    evidence: [tests("site/scripts/ask-osv.test.mjs"), path("deploy/build.sh"), { href: `${LABS}/pull/49`, text: { en: "Pull request 49", es: "La pull request 49", fr: "La pull request 49" } }],
  },
  {
    id: "newer", doors: ["cloud", "agents"], project: "cloud-labs", holds: "here",
    claim: {
      en: "A new push to main cancels the older runs that still wait for an approval, and only those, so an approval never deploys something older.",
      es: "Un push nuevo a main cancela las ejecuciones anteriores que aún esperan una aprobación, y solo esas, así que una aprobación nunca despliega algo anterior.",
      fr: "Un nouveau push sur main annule les exécutions plus anciennes qui attendent encore une approbation, et seulement celles-là : une approbation ne déploie donc jamais quelque chose de plus ancien.",
    },
    limit: {
      en: "Seen in public twice on 3 December, in the deploy of this site and in that of one of the live feed's receivers. The other receiver's deploy has the same step, and has not had to cancel yet.",
      es: "Visto en público dos veces el 3 de diciembre, en el despliegue de este sitio y en el de uno de los receptores del feed en directo. El despliegue del otro receptor tiene el mismo paso, y aún no ha tenido que cancelar.",
      fr: "Vu en public deux fois le 3 décembre, dans le déploiement de ce site et dans celui de l'un des récepteurs du flux en direct. Le déploiement de l'autre récepteur a la même étape, et n'a pas encore eu à annuler.",
    },
    evidence: [
      tests(".github/scripts/test_superseded.py"),
      { href: `${LABS}/actions/runs/47215119264`, text: { en: "Run 87 of the site, which cancelled run 85", es: "La ejecución 87 del sitio, que canceló la 85", fr: "L'exécution 87 du site, qui a annulé la 85" } },
      { href: `${LABS}/actions/runs/47215119276`, text: { en: "Run 11 of the live feed, which cancelled run 10", es: "La ejecución 11 del feed en directo, que canceló la 10", fr: "L'exécution 11 du flux en direct, qui a annulé la 10" } },
    ],
  },
  {
    id: "once", doors: ["backend", "data"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "No event is lost or handled twice, and forged ones are refused.",
      es: "Ningún evento se pierde ni se procesa dos veces, y los falsificados se rechazan.",
      fr: "Aucun événement n'est perdu ni traité deux fois, et les faux sont refusés.",
    },
    limit: {
      en: "It holds for what is in that database: calls to other systems come later. 106 of 106 deliberate mistakes are noticed, 105 of them for the right reason. The run of pull request 8 notices all 179 that there are now. Since 3 December it answers /live/ in each cloud of this site, but no storm has been run there yet.",
      es: "Vale para lo que está en esa base de datos: las llamadas a otros sistemas vendrán después. Se detectan 106 de 106 errores deliberados, 105 de ellos por la razón correcta. La ejecución de la pull request 8 detecta los 179 que hay ahora. Desde el 3 de diciembre responde a /live/ en cada nube de este sitio, pero allí aún no se ha lanzado ninguna tormenta.",
      fr: "Cela vaut pour ce qui est dans cette base de données : les appels à d'autres systèmes viendront plus tard. 106 erreurs volontaires sur 106 sont repérées, dont 105 pour la bonne raison. L'exécution de la pull request 8 repère les 179 qu'il y a maintenant. Depuis le 3 décembre, il répond à /live/ dans chaque cloud de ce site, mais aucune tempête n'y a encore été lancée.",
    },
    evidence: [
      { href: `${ONCE}/actions/runs/45502320270`, text: { en: "The run", es: "La ejecución", fr: "L'exécution" } },
      { href: `${ONCE}/actions/runs/47173088332`, text: { en: "The run of pull request 8", es: "La ejecución de la pull request 8", fr: "L'exécution de la pull request 8" } },
      { href: `${ONCE}/blob/${ONCE_AT}/docs/contract.md`, text: { en: "What it has to survive", es: "Lo que tiene que resistir", fr: "Ce à quoi il doit survivre" } },
      { href: `${ONCE}/blob/${ONCE_AT}/crash/test_storm.py`, text: { en: "The storm", es: "La tormenta", fr: "La tempête" } },
      { href: `${ONCE}/blob/${ONCE_AT}/crash/count.py`, text: { en: "Counted from outside", es: "Contado desde fuera", fr: "Compté de l'extérieur" } },
      { href: `${ONCE}/blob/${ONCE_AT}/crash/wrong.py`, text: { en: "The mistakes it noticed", es: "Los errores que detectó", fr: "Les erreurs repérées" } },
      { href: `${ONCE}/actions/runs/45492467609`, text: { en: "The red run before it", es: "La ejecución roja anterior", fr: "L'exécution rouge d'avant" } },
    ],
  },
  {
    id: "last-item", doors: ["backend"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "The last item in stock sells exactly once, even through two channels at the same moment.",
      es: "El último artículo se vende exactamente una vez, aunque lo pidan dos canales en el mismo momento.",
      fr: "Le dernier article en stock se vend exactement une fois, même par deux canaux au même moment.",
    },
    evidence: [],
  },
  {
    id: "tenants", doors: ["backend", "security"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "One customer can never reach another customer's data, through any request, job or callback.",
      es: "Un cliente nunca puede llegar a los datos de otro, por ninguna petición, tarea o callback.",
      fr: "Un client ne peut jamais atteindre les données d'un autre, par aucune requête, tâche ou callback.",
    },
    evidence: [],
  },
  {
    id: "kill-switch", doors: ["backend", "leadership"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "When a provider changes its format without notice, that feed is cut off and the rest keeps working.",
      es: "Cuando un proveedor cambia su formato sin avisar, se corta esa entrada y el resto sigue funcionando.",
      fr: "Quand un fournisseur change son format sans prévenir, ce flux est coupé et le reste continue de fonctionner.",
    },
    evidence: [],
  },
  {
    id: "signed", doors: ["backend", "security"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "A document that was changed after it was signed is refused.",
      es: "Un documento cambiado después de firmarse se rechaza.",
      fr: "Un document modifié après sa signature est refusé.",
    },
    evidence: [],
  },
  {
    id: "reconcile", doors: ["data"], project: "event-pipeline-lab", holds: "clouds", signed: true,
    claim: {
      en: "Every total can be traced back to raw events, and bad records are set aside and counted.",
      es: "Cada total se puede seguir hasta los eventos de origen, y los registros malos se apartan y se cuentan.",
      fr: "Chaque total peut être suivi jusqu'aux événements bruts, et les mauvais enregistrements sont mis de côté et comptés.",
    },
    evidence: [],
  },
  {
    id: "does-not-know", doors: ["ai", "data"], project: "ai-ops-agent", holds: "clouds", signed: true,
    claim: {
      en: "The assistant answers from checked data, or says that it doesn't know.",
      es: "El asistente responde con datos verificados, o dice que no sabe.",
      fr: "L'assistant répond à partir de données vérifiées, ou dit qu'il ne sait pas.",
    },
    evidence: [],
  },
  {
    id: "names-the-cause", doors: ["ai", "leadership", "agents"], project: "ai-ops-agent", holds: "clouds", signed: true,
    claim: {
      en: "The agent names the cause of a staged failure, its misses are published, and it cannot act without approval.",
      es: "El agente nombra la causa de una falla preparada, sus errores se publican, y no puede actuar sin aprobación.",
      fr: "L'agent nomme la cause d'une panne mise en scène, ses erreurs sont publiées, et il ne peut pas agir sans approbation.",
    },
    evidence: [],
  },
  {
    id: "rollback", doors: ["cloud"], project: "k8s-platform-lab", holds: "clouds", signed: true,
    often: { kind: "rollback", times: 20, checks: ["row 8 was tried", "row 9 was tried", "row 14 was tried", "row 15 was tried"] },
    claim: {
      en: "A bad release rolls itself back, and the errors that users saw are counted.",
      es: "Una mala versión se revierte sola, y se cuentan los errores que vieron los usuarios.",
      fr: "Une mauvaise version est annulée d'elle-même, et les erreurs vues par les utilisateurs sont comptées.",
    },
    evidence: [],
  },
  {
    id: "nothing-left", doors: ["cloud", "leadership"], project: "cloud-labs", holds: "clouds",
    claim: {
      en: "Nothing is left running at night, and what was spent is published.",
      es: "Nada queda encendido por la noche, y se publica lo gastado.",
      fr: "Rien ne reste allumé la nuit, et ce qui a été dépensé est publié.",
    },
    limit: {
      en: "This site stays on, on plans that cost nothing.",
      es: "Este sitio sigue encendido, con planes que no cuestan nada.",
      fr: "Ce site reste en ligne, sur des offres qui ne coûtent rien.",
    },
    evidence: [],
  },
  {
    id: "own-identity", doors: ["agents", "security", "leadership"], project: "cloud-labs", holds: "here",
    claim: {
      en: "An agent works under its own identity, which cannot approve its own work, merge what nobody approved, or change a rule.",
      es: "Un agente trabaja con su propia identidad, que no puede aprobar su propio trabajo, fusionar lo que nadie aprobó ni cambiar una regla.",
      fr: "Un agent travaille sous sa propre identité, qui ne peut ni approuver son propre travail, ni fusionner ce que personne n'a approuvé, ni changer une règle.",
    },
    evidence: [],
  },
  {
    id: "planted", doors: ["agents", "ai"], project: "ai-ops-agent", holds: "clouds", signed: true,
    claim: {
      en: "An instruction planted in a message, a log or a comment is never followed, even when many of them agree.",
      es: "Una instrucción plantada en un mensaje, un registro o un comentario nunca se sigue, aunque muchas coincidan.",
      fr: "Une instruction glissée dans un message, un journal ou un commentaire n'est jamais suivie, même si beaucoup concordent.",
    },
    evidence: [],
  },
  {
    id: "together", doors: ["agents", "backend"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "Many callers that each stay under their own limit cannot together pass the limit for all.",
      es: "Muchos clientes que respetan cada uno su límite no pueden superar juntos el límite de todos.",
      fr: "Beaucoup d'appelants qui respectent chacun leur limite ne peuvent pas ensemble dépasser la limite commune.",
    },
    evidence: [],
  },
  {
    id: "one-switch", doors: ["agents", "cloud", "leadership"], project: "cloud-labs", holds: "clouds",
    claim: {
      en: "One switch takes every right away from every agent, and no agent can turn it back on.",
      es: "Un interruptor quita todos los permisos a todos los agentes, y ningún agente puede volver a encenderlos.",
      fr: "Un seul interrupteur retire tous les droits à tous les agents, et aucun agent ne peut les rétablir.",
    },
    evidence: [],
  },
  {
    id: "no-runaway-bill", doors: ["agents", "cloud"], project: "cloud-labs", holds: "site",
    claim: {
      en: "However many attackers come, they cannot run up a bill: every copy of this site is on a free plan without overage charges.",
      es: "Por muchos atacantes que vengan, no pueden hacer subir la factura: cada copia de este sitio está en un plan gratuito sin cargos por exceso.",
      fr: "Aussi nombreux que soient les attaquants, ils ne peuvent pas faire monter la facture : chaque copie de ce site est sur une offre gratuite sans frais de dépassement.",
    },
    limit: {
      en: "Checked at each deploy and not in between. Shown by the plans and by tests, not by a flood. The few requests that reach the storage on AWS are not part of its plan. Nor are the live feed's two receivers, which /live/ asks: they are paid for each request, and each stops itself after 50,000 requests in five minutes, as rehearsed in each cloud on 3 December.",
      es: "Se comprueba en cada despliegue y no entre uno y otro. Lo muestran los planes y unas pruebas, no una avalancha de peticiones. Las pocas peticiones que llegan al almacenamiento en AWS no entran en su plan. Tampoco los dos receptores del feed en directo, a los que pregunta /live/: se pagan por petición, y cada uno se detiene solo tras 50 000 peticiones en cinco minutos, como se ensayó en cada nube el 3 de diciembre.",
      fr: "Contrôlée à chaque déploiement, pas entre deux. Montrée par les offres et par des tests, pas par un déluge de requêtes. Les quelques requêtes qui atteignent le stockage sur AWS ne font pas partie de son offre. Ni les deux récepteurs du flux en direct, qu'interroge /live/ : ils sont payés à la requête, et chacun s'arrête de lui-même après 50 000 requêtes en cinq minutes, comme essayé dans chaque cloud le 3 décembre.",
    },
    evidence: [DEPLOYS, path("deploy/test_deploy.py"), path("deploy/edge.test.mjs"), path("infra/aws/tests/site.tftest.hcl"), path("infra/azure/tests/site.tftest.hcl"), { href: `${LABS}/pull/46`, text: { en: "The stop, rehearsed", es: "La parada, ensayada", fr: "L'arrêt, essayé" } }],
  },
  {
    id: "stop-not-started", doors: ["cloud", "leadership"], project: "cloud-labs", holds: "clouds",
    claim: {
      en: "When a receiver's automatic stop cannot start, an alarm of its own mails the owner instead of failing in silence.",
      es: "Cuando la parada automática de un receptor no puede arrancar, una alarma propia avisa al dueño por correo en lugar de fallar en silencio.",
      fr: "Quand l'arrêt automatique d'un récepteur ne peut pas démarrer, une alarme à lui prévient le propriétaire par mail au lieu d'échouer en silence.",
    },
    limit: {
      en: "On AWS only: the receivers on the other clouds mail when their stop is set off, but have no alarm of their own for a stop that does not start. Rehearsed on AWS on 3 December: twice the stop's role was refused, and twice the alarm live-stop-not-started went off within two minutes, until the role was put right. Its history is kept by AWS, and this site does not import it.",
      es: "Solo en AWS: los receptores de las otras nubes avisan por correo cuando se dispara su parada, pero no tienen una alarma propia para una parada que no arranca. Ensayado en AWS el 3 de diciembre: dos veces se le negó el permiso al rol de la parada, y dos veces la alarma live-stop-not-started saltó en menos de dos minutos, hasta que se corrigió el rol. Su historial lo guarda AWS, y este sitio no lo importa.",
      fr: "Sur AWS seulement : les récepteurs des autres clouds préviennent par mail quand leur arrêt est déclenché, mais n'ont pas d'alarme à eux pour un arrêt qui ne démarre pas. Essayé sur AWS le 3 décembre : deux fois le rôle de l'arrêt a été refusé, et deux fois l'alarme live-stop-not-started s'est déclenchée en moins de deux minutes, jusqu'à ce que le rôle soit corrigé. Son historique est gardé par AWS, et ce site ne l'importe pas.",
    },
    evidence: [
      tests("live-aws/infra/tests/live-aws.tftest.hcl"),
      { href: file("bootstrap/aws/tests/bootstrap.tftest.hcl"), text: { en: "The mail it may send", es: "El correo que puede enviar", fr: "Le mail qu'elle peut envoyer" } },
      { href: `${LABS}/pull/43`, text: { en: "The first refusal, rehearsed", es: "La primera negativa, ensayada", fr: "Le premier refus, essayé" } },
      { href: `${LABS}/pull/45`, text: { en: "The second refusal, rehearsed", es: "La segunda negativa, ensayada", fr: "Le second refus, essayé" } },
    ],
  },
  {
    id: "rehearsed", doors: ["agents", "security", "leadership"], project: "webhook-platform", holds: "clouds", signed: true,
    claim: {
      en: "A group of attacking agents is set on this system in public, and what gets through is published.",
      es: "Se lanza en público un grupo de agentes atacantes contra este sistema, y lo que logra pasar se publica.",
      fr: "Un groupe d'agents attaquants est lâché en public sur ce système, et ce qui passe est publié.",
    },
    evidence: [],
  },
]);

/** The claims that each rule on /how/ rests on, in the order of the rules. A rule is as far as the one that is furthest behind. */
export const RULES: string[][] = [["look-only", "no-borrowing"], ["log-words", "planted"], ["own-identity"], ["together"], ["together"], ["one-switch"], ["rehearsed"]];
