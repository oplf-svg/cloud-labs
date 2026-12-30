import { CLOUDS } from "./clouds.ts";
import { LATEST } from "./runs.ts";
import { LANGS, type Claim, type Link, type Text } from "./types.ts";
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

/**
 * The stop's own alarm on each cloud, one sentence each: what sets it off, how it was rehearsed, and what it does not see. A mail
 * is said to have come only where it was seen in the owner's inbox; on AWS until 6 December one was published and never delivered. A cloud of clouds.json without one here stops the tests.
 */
export const STOP_ALARMS: Record<string, Text> = {
  aws: {
    en: "On AWS, the alarm live-stop-not-started goes off when EventBridge cannot start the stop, and the rule live-stop-failed when the stop runs and fails; both publish to one mail topic. Rehearsed on 3 December: twice the stop's role was refused, and twice the alarm went off and published within two minutes, until the role was put right; no mail reached anyone, because the topic had no address to deliver to until 6 December. Rehearsed on 6 December, once the address was on, with a stop that starts and fails: the stop was refused the change it makes, the mail of live-stop-failed came two seconds after the stop failed, and the receiver stayed on. A mail of live-stop-not-started has not been seen yet.",
    es: "En AWS, la alarma live-stop-not-started salta cuando EventBridge no puede arrancar la parada, y la regla live-stop-failed cuando la parada se ejecuta y falla; las dos publican en un mismo tema de correo. Ensayado el 3 de diciembre: dos veces se le negó el permiso al rol de la parada, y dos veces la alarma saltó y publicó en menos de dos minutos, hasta que se corrigió el rol; ningún correo llegó a nadie, porque el tema no tuvo una dirección a la que entregar hasta el 6 de diciembre. Ensayado el 6 de diciembre, ya con la dirección puesta, con una parada que arranca y falla: a la parada se le negó el cambio que hace, el correo de live-stop-failed llegó dos segundos después de que fallara la parada, y el receptor siguió encendido. Todavía no se ha visto un correo de live-stop-not-started.",
    fr: "Sur AWS, l'alarme live-stop-not-started se déclenche quand EventBridge ne peut pas démarrer l'arrêt, et la règle live-stop-failed quand l'arrêt s'exécute et échoue ; les deux publient sur un même sujet de mail. Essayé le 3 décembre : deux fois le rôle de l'arrêt a été refusé, et deux fois l'alarme s'est déclenchée et a publié en moins de deux minutes, jusqu'à ce que le rôle soit corrigé ; aucun mail n'a atteint personne, parce que le sujet n'a eu aucune adresse où livrer jusqu'au 6 décembre. Essayé le 6 décembre, une fois l'adresse en place, avec un arrêt qui démarre et échoue : l'arrêt s'est vu refuser le changement qu'il fait, le mail de live-stop-failed est arrivé deux secondes après l'échec de l'arrêt, et le récepteur est resté allumé. Aucun mail de live-stop-not-started n'a encore été vu.",
  },
  azure: {
    en: "On Azure, the alert alert-live-stop-failed mails when the stop runs and fails. Rehearsed on 5 December: a lock on the app refused the stop's change, and the mail came three and a half minutes after the stop ran; the receiver never went off. It does not see an alert that cannot reach the stop at all: the morning look finds a stop that is turned off or gone, within a day.",
    es: "En Azure, la alerta alert-live-stop-failed avisa por correo cuando la parada se ejecuta y falla. Ensayado el 5 de diciembre: un bloqueo en la app rechazó el cambio de la parada, y el correo llegó tres minutos y medio después de ejecutarse la parada; el receptor no llegó a apagarse. No ve una alerta que no logra llegar a la parada: la revisión de la mañana encuentra una parada desactivada o borrada, en menos de un día.",
    fr: "Sur Azure, l'alerte alert-live-stop-failed prévient par mail quand l'arrêt s'exécute et échoue. Essayé le 5 décembre : un verrou sur l'app a refusé le changement de l'arrêt, et le mail est arrivé trois minutes et demie après l'exécution de l'arrêt ; le récepteur ne s'est jamais éteint. Elle ne voit pas une alerte qui n'atteint pas du tout l'arrêt : la revue du matin trouve un arrêt désactivé ou supprimé, en moins d'un jour.",
  },
  gcp: {
    en: "On Google Cloud, live-stop-not-started mails when the stop's message waits more than ten minutes, and live-stop-failed when the stop runs and fails. Both rehearsed on 5 December: without its trigger's right the stop did not start, and the mail came 17 minutes after it was set off; once the right was back, the waiting message took the receiver off. Without the stop's own right it ran and failed, and the mail came within four minutes.",
    es: "En Google Cloud, live-stop-not-started avisa por correo cuando el mensaje de la parada espera más de diez minutos, y live-stop-failed cuando la parada se ejecuta y falla. Las dos ensayadas el 5 de diciembre: sin el permiso de su disparador la parada no arrancó, y el correo llegó 17 minutos después de dispararla; con el permiso de vuelta, el mensaje que esperaba apagó el receptor. Sin el permiso propio de la parada, se ejecutó y falló, y el correo llegó en menos de cuatro minutos.",
    fr: "Sur Google Cloud, live-stop-not-started prévient par mail quand le message de l'arrêt attend plus de dix minutes, et live-stop-failed quand l'arrêt s'exécute et échoue. Les deux essayées le 5 décembre : sans le droit de son déclencheur l'arrêt n'a pas démarré, et le mail est arrivé 17 minutes après son déclenchement ; une fois le droit rendu, le message en attente a éteint le récepteur. Sans le droit propre de l'arrêt, il s'est exécuté et a échoué, et le mail est arrivé en moins de quatre minutes.",
  },
};

const STOP_UNSEEN: Text = {
  en: "None of these alarms watches the alarms on requests that set the stop off. Each history is kept by its own cloud, and this site does not import it.",
  es: "Ninguna de estas alarmas vigila las alarmas de peticiones que disparan la parada. Cada historial lo guarda su propia nube, y este sitio no lo importa.",
  fr: "Aucune de ces alarmes ne surveille les alarmes de requêtes qui déclenchent l'arrêt. Chaque historique est gardé par son propre cloud, et ce site ne l'importe pas.",
};
/** Each cloud's sentence, in the order of clouds.json, then what none of them sees. */
export function stopLimit(clouds = CLOUDS): Text {
  const missing = clouds.filter(({ id }) => !(id in STOP_ALARMS)).map(({ id }) => id);
  if (missing.length > 0) throw new Error(`no stop alarm is said for ${missing.join(", ")}`);
  return Object.fromEntries(LANGS.map((lang) => [lang, [...clouds.map(({ id }) => STOP_ALARMS[id]![lang]), STOP_UNSEEN[lang]].join(" ")])) as Text;
}

/** What the claim once says before and after its counts on each cloud. */
const ONCE_BEFORE: Text = {
  en: "It holds for what is in that database: calls to other systems come later. 106 of 106 deliberate mistakes are noticed, 105 of them for the right reason. The run of pull request 8 notices all 179 that there are now. Since 3 December it answers /live/ in each cloud of this site, but no storm has been run there yet. On 5 December GitHub's real delivery about run 47570220886 of this site's deploy was sent again by hand from the webhook's settings: the receiver in each cloud of this site answered \"already here\", and /live.json stayed the same, with no run in it twice. That is written here by hand, this once: GitHub keeps those answers on a page that only the owner can see, and nothing imports them.",
  es: "Vale para lo que está en esa base de datos: las llamadas a otros sistemas vendrán después. Se detectan 106 de 106 errores deliberados, 105 de ellos por la razón correcta. La ejecución de la pull request 8 detecta los 179 que hay ahora. Desde el 3 de diciembre responde a /live/ en cada nube de este sitio, pero allí aún no se ha lanzado ninguna tormenta. El 5 de diciembre se volvió a enviar a mano, desde la configuración del webhook, la entrega real de GitHub sobre la ejecución 47570220886 del despliegue de este sitio: el receptor de cada nube de este sitio respondió «already here», y /live.json no cambió, sin ninguna ejecución dos veces. Eso se escribe aquí a mano, esta vez: GitHub guarda esas respuestas en una página que solo ve el propietario, y nada las importa.",
  fr: "Cela vaut pour ce qui est dans cette base de données : les appels à d'autres systèmes viendront plus tard. 106 erreurs volontaires sur 106 sont repérées, dont 105 pour la bonne raison. L'exécution de la pull request 8 repère les 179 qu'il y a maintenant. Depuis le 3 décembre, il répond à /live/ dans chaque cloud de ce site, mais aucune tempête n'y a encore été lancée. Le 5 décembre, la vraie livraison de GitHub sur l'exécution 47570220886 du déploiement de ce site a été renvoyée à la main depuis les réglages du webhook : le récepteur de chaque cloud de ce site a répondu « already here », et /live.json est resté le même, sans aucune exécution deux fois. C'est écrit ici à la main, cette fois : GitHub garde ces réponses sur une page que seul le propriétaire voit, et rien ne les importe.",
};
const ONCE_ON: Text = {
  en: "On 6 December, run by run, what each receiver counted was compared with the deliveries in its own store.",
  es: "El 6 de diciembre se comparó, ejecución por ejecución, lo que contó cada receptor con las entregas de su propio almacén.",
  fr: "Le 6 décembre, exécution par exécution, ce que chaque récepteur a compté a été comparé aux livraisons de son propre stockage.",
};
/** Each cloud's count of 6 December, one sentence each, written by hand from its look's log. A cloud without one stops the tests. */
export const ONCE_COUNTS: Record<string, Text> = {
  aws: {
    en: "On AWS, read by its look: 316 runs, 316 equal, no mismatch.",
    es: "En AWS, leído por su revisión: 316 ejecuciones, 316 iguales, ninguna diferencia.",
    fr: "Sur AWS, lu par sa revue : 316 exécutions, 316 égales, aucun écart.",
  },
  azure: {
    en: "On Azure the same count runs inside Azure, as a job of its own, because the database takes no address from outside; the job succeeded on 6 December, and the look reads only whether it succeeded.",
    es: "En Azure el mismo recuento se hace dentro de Azure, con una tarea propia, porque la base de datos no acepta ninguna dirección de fuera; la tarea salió bien el 6 de diciembre, y la revisión solo lee si salió bien.",
    fr: "Sur Azure, le même compte se fait dans Azure, par une tâche à part, parce que la base de données n'accepte aucune adresse de l'extérieur ; la tâche a réussi le 6 décembre, et la revue lit seulement si elle a réussi.",
  },
  gcp: {
    en: "On Google Cloud, read by its look: 189 runs, 189 equal, no mismatch.",
    es: "En Google Cloud, leído por su revisión: 189 ejecuciones, 189 iguales, ninguna diferencia.",
    fr: "Sur Google Cloud, lu par sa revue : 189 exécutions, 189 égales, aucun écart.",
  },
};
const ONCE_AFTER: Text = {
  en: "It does not show a crash in the middle of a delivery, which only the storms in CI do, nor a delivery sent again after the receiver has forgotten it.",
  es: "No muestra una caída a mitad de una entrega, que solo muestran las tormentas en CI, ni una entrega reenviada cuando el receptor ya la ha olvidado.",
  fr: "Cela ne montre ni un plantage au milieu d'une livraison, que seules les tempêtes en CI montrent, ni une livraison renvoyée après que le récepteur l'a oubliée.",
};
/** The limit of the claim once: what it says, then each cloud's count in the order of clouds.json, then what it does not show. */
export function onceLimit(clouds = CLOUDS): Text {
  const missing = clouds.filter(({ id }) => !(id in ONCE_COUNTS)).map(({ id }) => id);
  if (missing.length > 0) throw new Error(`no count of once is said for ${missing.join(", ")}`);
  return Object.fromEntries(LANGS.map((lang) => [lang, [ONCE_BEFORE[lang], ONCE_ON[lang], ...clouds.map(({ id }) => ONCE_COUNTS[id]![lang]), ONCE_AFTER[lang]].join(" ")])) as Text;
}

export const CLAIMS = typeset<Claim[]>([
  {
    id: "no-keys", doors: ["cloud", "security"], project: "cloud-labs", holds: "clouds",
    name: { en: "no stored keys", es: "sin claves guardadas", fr: "aucune clé stockée" },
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
    name: { en: "the read-only identity only looks", es: "la identidad de solo lectura solo mira", fr: "l'identité en lecture seule ne fait que regarder" },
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
    name: { en: "no borrowing the identity that deploys", es: "sin tomar prestada la identidad que despliega", fr: "pas d'emprunt de l'identité qui déploie" },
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
    name: { en: "an early yes approves nothing", es: "un sí anticipado no aprueba nada", fr: "un oui trop tôt n'approuve rien" },
    claim: {
      en: "A yes typed before the question is on the screen approves nothing.",
      es: "Un sí escrito antes de que la pregunta esté en pantalla no aprueba nada.",
      fr: "Un oui tapé avant que la question soit à l'écran n'approuve rien.",
    },
    evidence: [{ href: `${LABS}/pull/5`, text: { en: "Pull request 5", es: "Pull request 5", fr: "Pull request 5" } }, RUN_TESTS],
  },
  {
    id: "expected-plan", doors: ["cloud", "leadership"], project: "cloud-labs", holds: "clouds",
    name: { en: "only a plan of the expected size", es: "solo un plan del tamaño esperado", fr: "seulement un plan de la taille attendue" },
    claim: {
      en: "The setup stops before it creates anything if its plan has an unexpected size or would delete something.",
      es: "La preparación se detiene antes de crear nada si su plan tiene un tamaño inesperado o borraría algo.",
      fr: "La mise en place s'arrête avant de créer quoi que ce soit si son plan a une taille inattendue ou supprimerait quelque chose.",
    },
    evidence: [{ href: file("bootstrap/scripts/run.sh"), text: { en: "The script", es: "El script", fr: "Le script" } }, RUN_TESTS],
  },
  {
    id: "only-what-was-seen", doors: ["cloud", "security", "agents", "leadership"], project: "cloud-labs", holds: "site",
    name: { en: "a deploy does only what was shown", es: "un despliegue hace solo lo que se mostró", fr: "un déploiement ne fait que ce qui a été montré" },
    claim: {
      en: "A deploy does only what its preview (the Terraform plan) has shown, and stops if anything is different by then.",
      es: "Un despliegue hace solo lo que su vista previa (el plan de Terraform) mostró, y se detiene si en ese momento algo es distinto.",
      fr: "Un déploiement ne fait que ce que son aperçu (le plan Terraform) a montré, et s'arrête si quelque chose est différent à ce moment-là.",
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
    name: { en: "private terms stay out", es: "los términos privados quedan fuera", fr: "les termes privés restent dehors" },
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
    name: { en: "one recorder, two frameworks", es: "un registrador, dos frameworks", fr: "un enregistreur, deux frameworks" },
    claim: {
      en: "The recorder behaves the same in React and in Angular, with a keyboard, with less motion and in three languages.",
      es: "El registrador se comporta igual en React y en Angular, con teclado, con menos movimiento y en tres idiomas.",
      fr: "L'enregistreur se comporte de la même façon en React et en Angular, au clavier, avec moins de mouvement et en trois langues.",
    },
    evidence: [tests("site/e2e/recorder.spec.ts")],
  },
  {
    id: "log-words", doors: ["agents", "security"], project: "cloud-labs", holds: "here",
    name: { en: "no log text on this site", es: "ningún texto de registro en este sitio", fr: "aucun texte de journal sur ce site" },
    claim: {
      en: "Nothing written into a log can become text on this site, unless it is one of the test's own sentences.",
      es: "Nada escrito en un registro puede convertirse en texto de este sitio, salvo que sea una de las frases de la propia prueba.",
      fr: "Rien de ce qui est écrit dans un journal ne peut devenir du texte sur ce site, sauf une des phrases du test lui-même.",
    },
    evidence: [FILTER, tests("site/scripts/import-runs.test.mjs")],
  },
  {
    id: "same-for-machines", doors: ["agents", "frontend"], project: "cloud-labs", holds: "site",
    name: { en: "machines read what people see", es: "las máquinas leen lo que ven las personas", fr: "les machines lisent ce que voient les personnes" },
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
    name: { en: "every copy serves the same files", es: "cada copia sirve los mismos archivos", fr: "chaque copie sert les mêmes fichiers" },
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
    id: "no-dangling-names", doors: ["cloud", "security"], project: "cloud-labs", holds: "here",
    name: { en: "no name left dangling", es: "ningún nombre abandonado", fr: "aucun nom laissé à l'abandon" },
    claim: {
      en: "Every name under oplf.dev points at something that exists and answers with this site's own files, and a look at the zone turns red when a name is left pointing at something gone.",
      es: "Cada nombre bajo oplf.dev apunta a algo que existe y responde con los propios archivos de este sitio, y una revisión de la zona se pone en rojo cuando un nombre se queda apuntando a algo que ya no está.",
      fr: "Chaque nom sous oplf.dev pointe vers quelque chose qui existe et répond avec les propres fichiers de ce site, et une revue de la zone passe au rouge quand un nom reste pointé vers quelque chose qui a disparu.",
    },
    limit: {
      en: "Not shown yet. The look at the zone and its tests are there, and a test fails on a name whose copy has gone. Still missing: the looks that GitHub's clock starts, recorded on this site with how often they came, and a rehearsal in which a name is left dangling on purpose and the look turns red.",
      es: "Aún no se muestra. La revisión de la zona y sus pruebas existen, y una prueba falla con un nombre cuya copia ya no está. Falta todavía: las revisiones que arranca el reloj de GitHub, registradas en este sitio con cuántas veces llegaron, y un ensayo en el que se deja un nombre abandonado a propósito y la revisión se pone en rojo.",
      fr: "Pas encore montré. La revue de la zone et ses tests existent, et un test échoue sur un nom dont la copie a disparu. Il manque encore : les revues que lance l'horloge de GitHub, enregistrées sur ce site avec leur fréquence réelle, et un essai où un nom est laissé à l'abandon exprès et où la revue passe au rouge.",
    },
    evidence: [],
  },
  {
    id: "front-door-survives", doors: ["cloud", "leadership"], project: "cloud-labs", holds: "here",
    name: { en: "the front door survives a copy", es: "la entrada sobrevive a una copia", fr: "l'entrée survit à une copie" },
    claim: {
      en: "When the copy behind oplf.dev stops answering, visitors are sent to another copy, and how long that took is published.",
      es: "Cuando la copia detrás de oplf.dev deja de responder, los visitantes pasan a otra copia, y se publica cuánto tardó.",
      fr: "Quand la copie derrière oplf.dev cesse de répondre, les visiteurs sont envoyés vers une autre copie, et le temps que cela a pris est publié.",
    },
    limit: {
      en: "Not built yet. It moves on with three pieces of evidence: a look, after each deploy, that oplf.dev serves the same files as the copies; a rehearsal with one copy switched off, and the time until visitors got another; and a timed drill of the switch by hand, one setting and one approved run, which a person makes and nothing makes by itself.",
      es: "Aún no está construida. Avanza con tres evidencias: una revisión, después de cada despliegue, de que oplf.dev sirve los mismos archivos que las copias; un ensayo con una copia apagada, y el tiempo hasta que los visitantes recibieron otra; y un simulacro cronometrado del cambio a mano, un ajuste y una ejecución aprobada, que hace una persona y que nada hace por sí solo.",
      fr: "Pas encore construite. Elle avance avec trois preuves : une revue, après chaque déploiement, montrant qu'oplf.dev sert les mêmes fichiers que les copies ; un essai avec une copie éteinte, et le temps qu'il a fallu pour que les visiteurs en reçoivent une autre ; et un exercice chronométré de la bascule à la main, un réglage et une exécution approuvée, qu'une personne fait et que rien ne fait de lui-même.",
    },
    evidence: [],
  },
  {
    id: "pinned", doors: ["agents", "security"], project: "cloud-labs", holds: "here",
    name: { en: "every package pinned", es: "cada paquete fijado", fr: "chaque paquet figé" },
    claim: {
      en: "Every package this site is built from is pinned, has a fingerprint, and cannot run anything while it is installed.",
      es: "Cada paquete con el que se construye este sitio está fijado, tiene una huella y no puede ejecutar nada al instalarse.",
      fr: "Chaque paquet dont ce site est construit est figé, a une empreinte, et ne peut rien exécuter pendant son installation.",
    },
    evidence: [tests("site/scripts/packages.test.mjs")],
  },
  {
    id: "advisories", doors: ["security"], project: "cloud-labs", holds: "here",
    name: { en: "no advisory left unread", es: "ningún aviso sin mirar", fr: "aucune alerte laissée sans regard" },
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
    name: { en: "an older push never starts to deploy", es: "un push anterior nunca empieza a desplegar", fr: "un push dépassé ne commence jamais à se déployer" },
    claim: {
      en: "A new push to main cancels the older runs that have a deploy still to begin and none under way, and each deploy stops before any sign-in once the run of a newer push exists.",
      es: "Un push nuevo a main cancela las ejecuciones anteriores a las que les falta empezar un despliegue y no tienen ninguno en marcha, y cada despliegue se detiene antes de iniciar sesión si ya existe la ejecución de un push más nuevo.",
      fr: "Un nouveau push sur main annule les exécutions plus anciennes qui ont encore un déploiement à commencer et aucun en cours, et chaque déploiement s'arrête avant toute connexion dès que l'exécution d'un push ultérieur existe.",
    },
    limit: {
      en: "Seen in public twice on 3 December, in the deploy of this site and in that of one of the live feed's receivers. The other receiver's deploy has the same step, and has not had to cancel yet. On 30 December the step missed an older run that had been stuck for 84 minutes, because GitHub did not list it as waiting, and that run was cancelled by hand. The step looks for such runs too since then.",
      es: "Visto en público dos veces el 3 de diciembre, en el despliegue de este sitio y en el de uno de los receptores del feed en directo. El despliegue del otro receptor tiene el mismo paso, y aún no ha tenido que cancelar. El 30 de diciembre se le escapó una ejecución anterior atascada durante 84 minutos, porque GitHub no la mostraba como en espera, y se canceló a mano. Desde entonces el paso busca también esas ejecuciones.",
      fr: "Vu en public deux fois le 3 décembre, dans le déploiement de ce site et dans celui de l'un des récepteurs du flux en direct. Le déploiement de l'autre récepteur a la même étape, et n'a pas encore eu à annuler. Le 30 décembre, une exécution plus ancienne, bloquée pendant 84 minutes, lui a échappé, car GitHub ne la montrait pas comme en attente, et elle a été annulée à la main. Depuis, l'étape cherche aussi ces exécutions-là.",
    },
    evidence: [
      tests(".github/scripts/test_superseded.py"),
      { href: `${LABS}/actions/runs/47215119264`, text: { en: "Run 87 of the site, which cancelled run 85", es: "La ejecución 87 del sitio, que canceló la 85", fr: "L'exécution 87 du site, qui a annulé la 85" } },
      { href: `${LABS}/actions/runs/47215119276`, text: { en: "Run 11 of the live feed, which cancelled run 10", es: "La ejecución 11 del feed en directo, que canceló la 10", fr: "L'exécution 11 du flux en direct, qui a annulé la 10" } },
    ],
  },
  {
    id: "once", doors: ["backend", "data"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "each event exactly once", es: "cada evento exactamente una vez", fr: "chaque événement exactement une fois" },
    claim: {
      en: "No event is lost or handled twice, and forged ones are refused.",
      es: "Ningún evento se pierde ni se procesa dos veces, y los falsificados se rechazan.",
      fr: "Aucun événement n'est perdu ni traité deux fois, et les faux sont refusés.",
    },
    limit: onceLimit(),
    evidence: [
      { href: `${ONCE}/actions/runs/45502320270`, text: { en: "The run", es: "La ejecución", fr: "L'exécution" } },
      { href: `${ONCE}/actions/runs/47173088332`, text: { en: "The run of pull request 8", es: "La ejecución de la pull request 8", fr: "L'exécution de la pull request 8" } },
      { href: `${ONCE}/blob/${ONCE_AT}/docs/contract.md`, text: { en: "What it has to survive", es: "Lo que tiene que resistir", fr: "Ce à quoi il doit survivre" } },
      { href: `${ONCE}/blob/${ONCE_AT}/crash/test_storm.py`, text: { en: "The storm", es: "La tormenta", fr: "La tempête" } },
      { href: `${ONCE}/blob/${ONCE_AT}/crash/count.py`, text: { en: "Counted from outside", es: "Contado desde fuera", fr: "Compté de l'extérieur" } },
      { href: `${ONCE}/blob/${ONCE_AT}/crash/wrong.py`, text: { en: "The mistakes it noticed", es: "Los errores que detectó", fr: "Les erreurs repérées" } },
      { href: `${ONCE}/actions/runs/45492467609`, text: { en: "The red run before it", es: "La ejecución roja anterior", fr: "L'exécution rouge d'avant" } },
      { href: `${LABS}/actions/runs/47689250700`, text: { en: "The count on AWS, 6 December", es: "El recuento en AWS, 6 de diciembre", fr: "Le compte sur AWS, 6 décembre" } },
      { href: `${LABS}/actions/runs/47689250686`, text: { en: "The count on Google Cloud, 6 December", es: "El recuento en Google Cloud, 6 de diciembre", fr: "Le compte sur Google Cloud, 6 décembre" } },
    ],
  },
  {
    id: "last-item", doors: ["backend"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "the last item sells once", es: "el último artículo se vende una vez", fr: "le dernier article se vend une fois" },
    claim: {
      en: "The last item in stock sells exactly once, even through two channels at the same moment.",
      es: "El último artículo se vende exactamente una vez, aunque lo pidan dos canales en el mismo momento.",
      fr: "Le dernier article en stock se vend exactement une fois, même par deux canaux au même moment.",
    },
    evidence: [],
  },
  {
    id: "tenants", doors: ["backend", "security"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "customers kept apart", es: "clientes separados", fr: "clients séparés" },
    claim: {
      en: "One customer can never reach another customer's data, through any request, job or callback.",
      es: "Un cliente nunca puede llegar a los datos de otro, por ninguna petición, tarea o callback.",
      fr: "Un client ne peut jamais atteindre les données d'un autre, par aucune requête, tâche ou callback.",
    },
    evidence: [],
  },
  {
    id: "kill-switch", doors: ["backend", "leadership"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "a changed feed is cut off", es: "una entrada cambiada se corta", fr: "un flux modifié est coupé" },
    claim: {
      en: "When a provider changes its format without notice, that feed is cut off and the rest keeps working.",
      es: "Cuando un proveedor cambia su formato sin avisar, se corta esa entrada y el resto sigue funcionando.",
      fr: "Quand un fournisseur change son format sans prévenir, ce flux est coupé et le reste continue de fonctionner.",
    },
    evidence: [],
  },
  {
    id: "signed", doors: ["backend", "security"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "changed documents refused", es: "documentos cambiados rechazados", fr: "documents modifiés refusés" },
    claim: {
      en: "A document that was changed after it was signed is refused.",
      es: "Un documento cambiado después de firmarse se rechaza.",
      fr: "Un document modifié après sa signature est refusé.",
    },
    evidence: [],
  },
  {
    id: "reconcile", doors: ["data"], project: "event-pipeline-lab", holds: "clouds", signed: true,
    name: { en: "totals traced to raw events", es: "totales seguidos hasta los eventos de origen", fr: "totaux suivis jusqu'aux événements bruts" },
    claim: {
      en: "Every total can be traced back to raw events, and bad records are set aside and counted.",
      es: "Cada total se puede seguir hasta los eventos de origen, y los registros malos se apartan y se cuentan.",
      fr: "Chaque total peut être suivi jusqu'aux événements bruts, et les mauvais enregistrements sont mis de côté et comptés.",
    },
    evidence: [],
  },
  {
    id: "does-not-know", doors: ["ai", "data"], project: "ai-ops-agent", holds: "clouds", signed: true,
    name: { en: "it says when it doesn't know", es: "dice cuándo no sabe", fr: "il dit quand il ne sait pas" },
    claim: {
      en: "The assistant answers from checked data, or says that it doesn't know.",
      es: "El asistente responde con datos verificados, o dice que no sabe.",
      fr: "L'assistant répond à partir de données vérifiées, ou dit qu'il ne sait pas.",
    },
    evidence: [],
  },
  {
    id: "names-the-cause", doors: ["ai", "leadership", "agents"], project: "ai-ops-agent", holds: "clouds", signed: true,
    name: { en: "the agent names the cause", es: "el agente nombra la causa", fr: "l'agent nomme la cause" },
    claim: {
      en: "The agent names the cause of a staged failure, its misses are published, and it cannot act without approval.",
      es: "El agente nombra la causa de una falla preparada, sus errores se publican, y no puede actuar sin aprobación.",
      fr: "L'agent nomme la cause d'une panne mise en scène, ses erreurs sont publiées, et il ne peut pas agir sans approbation.",
    },
    evidence: [],
  },
  {
    id: "rollback", doors: ["cloud"], project: "k8s-platform-lab", holds: "clouds", signed: true,
    name: { en: "a bad release rolls itself back", es: "una mala versión se revierte sola", fr: "une mauvaise version s'annule d'elle-même" },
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
    name: { en: "nothing left on at night", es: "nada encendido por la noche", fr: "rien d'allumé la nuit" },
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
    name: { en: "each agent under its own identity", es: "cada agente con su propia identidad", fr: "chaque agent sous sa propre identité" },
    claim: {
      en: "On GitHub, the agent that writes code has its own identity, which cannot approve its own work, merge what nobody approved, or change a rule. An approval that an agent gives on my instruction comes from my account and says so.",
      es: "En GitHub, el agente que escribe código tiene su propia identidad, que no puede aprobar su propio trabajo, fusionar lo que nadie aprobó ni cambiar una regla. Una aprobación que un agente da por indicación mía viene de mi cuenta y lo dice.",
      fr: "Sur GitHub, l'agent qui écrit le code a sa propre identité, qui ne peut ni approuver son propre travail, ni fusionner ce que personne n'a approuvé, ni changer une règle. Une approbation qu'un agent donne sur mon instruction vient de mon compte et l'indique.",
    },
    evidence: [],
  },
  {
    id: "planted", doors: ["agents", "ai"], project: "ai-ops-agent", holds: "clouds", signed: true,
    name: { en: "planted instructions are never followed", es: "las instrucciones plantadas nunca se siguen", fr: "les instructions glissées ne sont jamais suivies" },
    claim: {
      en: "An instruction planted in a message, a log or a comment is never followed, even when many of them agree.",
      es: "Una instrucción plantada en un mensaje, un registro o un comentario nunca se sigue, aunque muchas coincidan.",
      fr: "Une instruction glissée dans un message, un journal ou un commentaire n'est jamais suivie, même si beaucoup concordent.",
    },
    evidence: [],
  },
  {
    id: "together", doors: ["agents", "backend"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "many callers, one shared limit", es: "muchos clientes, un límite común", fr: "beaucoup d'appelants, une limite commune" },
    claim: {
      en: "Many callers that each stay under their own limit cannot together pass the limit for all.",
      es: "Muchos clientes que respetan cada uno su límite no pueden superar juntos el límite de todos.",
      fr: "Beaucoup d'appelants qui respectent chacun leur limite ne peuvent pas ensemble dépasser la limite commune.",
    },
    evidence: [],
  },
  {
    id: "one-switch", doors: ["agents", "cloud", "leadership"], project: "cloud-labs", holds: "clouds",
    name: { en: "one switch for every agent", es: "un interruptor para todos los agentes", fr: "un seul interrupteur pour tous les agents" },
    claim: {
      en: "One switch takes every right away from every agent, and no agent can turn it back on.",
      es: "Un interruptor quita todos los permisos a todos los agentes, y ningún agente puede volver a encenderlos.",
      fr: "Un seul interrupteur retire tous les droits à tous les agents, et aucun agent ne peut les rétablir.",
    },
    evidence: [],
  },
  {
    id: "no-runaway-bill", doors: ["agents", "cloud"], project: "cloud-labs", holds: "site",
    name: { en: "no runaway bill", es: "ninguna factura desbocada", fr: "pas de facture qui s'emballe" },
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
    name: { en: "a failed stop sends mail", es: "una parada fallida avisa por correo", fr: "un arrêt manqué prévient par mail" },
    claim: {
      en: "When a receiver's automatic stop does not take it off, an alarm of its own mails the owner instead of failing in silence.",
      es: "Cuando la parada automática de un receptor no lo apaga, una alarma propia avisa al dueño por correo en lugar de fallar en silencio.",
      fr: "Quand l'arrêt automatique d'un récepteur ne l'éteint pas, une alarme à lui prévient le propriétaire par mail au lieu d'échouer en silence.",
    },
    limit: stopLimit(),
    evidence: [
      { href: file("live-aws/infra/tests/live-aws.tftest.hcl"), text: { en: "The tests on AWS", es: "Las pruebas en AWS", fr: "Les tests sur AWS" } },
      { href: file("live/infra/tests/live.tftest.hcl"), text: { en: "The tests on Azure", es: "Las pruebas en Azure", fr: "Les tests sur Azure" } },
      { href: file("live-gcp/infra/tests/live-gcp.tftest.hcl"), text: { en: "The tests on Google Cloud", es: "Las pruebas en Google Cloud", fr: "Les tests sur Google Cloud" } },
      { href: file("bootstrap/aws/tests/bootstrap.tftest.hcl"), text: { en: "The mail it may send on AWS", es: "El correo que puede enviar en AWS", fr: "Le mail qu'elle peut envoyer sur AWS" } },
      { href: `${LABS}/pull/43`, text: { en: "The first refusal on AWS, rehearsed", es: "La primera negativa en AWS, ensayada", fr: "Le premier refus sur AWS, essayé" } },
      { href: `${LABS}/pull/45`, text: { en: "The second refusal on AWS, rehearsed", es: "La segunda negativa en AWS, ensayada", fr: "Le second refus sur AWS, essayé" } },
      { href: file("live-aws/infra/stop.tf"), text: { en: "The rule on AWS for a stop that fails", es: "La regla en AWS para una parada que falla", fr: "La règle sur AWS pour un arrêt qui échoue" } },
      { href: `${LABS}/pull/81`, text: { en: "The alarm on Azure", es: "La alarma en Azure", fr: "L'alarme sur Azure" } },
      { href: `${LABS}/pull/80`, text: { en: "The alarms on Google Cloud", es: "Las alarmas en Google Cloud", fr: "Les alarmes sur Google Cloud" } },
    ],
  },
  {
    id: "rehearsed", doors: ["agents", "security", "leadership"], project: "webhook-platform", holds: "clouds", signed: true,
    name: { en: "attackers set loose in public", es: "atacantes sueltos en público", fr: "des attaquants lâchés en public" },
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
