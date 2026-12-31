// The words of the page about the arena. They stand apart from the site's other words, because a browser loads them only with that page.
import type { Attack, HealerWord, Reason, Verdict } from "../arena/record.ts";
import type { Lang } from "./types.ts";
import { typeset } from "./typeset.ts";

export interface ArenaWords {
  name: string; hero: string; title: string; lead: string; recording: (day: string) => string; trial: string;
  stations: { sender: string; server: string; store: string; healer: string };
  server: { waits: string; takes: string; refuses: string; missing: string };
  waiting: (n: number) => string; accepted: (n: number, all: number) => string; stored: (n: number, all: number) => string; silent: string;
  clock: { label: string; seconds: (n: number) => string };
  controls: { play: string; pause: string; again: string; skip: string; speed: string; real: string; fast: string; place: string; second: (n: number) => string; choose: string; failed: string };
  strip: { title: string; about: string; attack: string };
  events: { begin: string; refuses: string; takes: string; failed: string; end: string; forged: (refused: number, accepted: number) => string; gap: (from: number, to: number) => string };
  healer: Record<HealerWord, (n: number) => string>;
  attacks: Record<Attack, { name: string; does: string; done: string; follows: string }>;
  results: Record<Verdict["result"], string> & { none: string };
  /** Without the seconds where they were not measured. */
  verdict: (verdict: Verdict, seconds: boolean) => string;
  why: Record<Reason, string>;
  /** In place of why.part_died, for a round that never began. */
  diedEarly: string;
  log: { title: string; caption: string; second: string; what: string };
  list: { title: string; lead: string };
  tally: { title: string; sum: (rounds: number, day: string) => string; results: (survived: number, won: number, unjudged: number) => string; attack: string; survived: string; of: (some: number, all: number) => string; down: string; unmeasured: string; each: string };
  group: { counts: (played: number, survived: number, won: number, unjudged: number) => string; unmeasured: (rounds: number) => string; lost: (messages: number, judged: number) => string; noneJudged: string };
  proof: { title: string; list: string[]; file: string; judge: string; healer: string; code: string };
  limits: { title: string; list: string[] };
  /** A round that runs now, and the door that starts one (arena/door.ts). */
  live: {
    closed: string; shut: string; unreachable: string; stale: string; stuck: string;
    open: (left: number) => string; used: string; yours: string; soon: (seconds: number) => string; running: string;
    off: string; trouble: string; busy: string; noAnswer: string;
    legend: string; start: (attack: string) => string; elsewhere: string; there: string;
    address: string; watch: string; now: string; over: string;
    starting: string; unready: string; lost: string; empty: string; news: string;
    unknown: string; unfetched: string; unplayed: string;
    show: string; next: string;
  };
  noScript: string;
}

const s = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;

export const ARENA: Record<Lang, ArenaWords> = typeset({
  en: {
    name: "The arena",
    hero: "Watch an attack",
    title: "Take it down. Watch it come back.",
    lead: "A copy of the live receiver runs on AWS only to be attacked. A program that is not told which attack comes watches it, and puts right what it finds broken. Another one counts afterwards, and says who won.",
    recording: (day) => `Recording of a real round of ${day}.`,
    trial: "Test data. This round never happened.",
    stations: { sender: "Sender", server: "Server", store: "Store", healer: "Healer" },
    server: { waits: "not asked yet", takes: "takes messages", refuses: "refuses messages", missing: "nothing written down" },
    waiting: (n) => (n === 0 ? "none waiting" : `${n} waiting`),
    accepted: (n, all) => `${n} of ${all} accepted`,
    stored: (n, all) => `${n} of ${all} stored, says the judge`,
    silent: "has written nothing down",
    clock: { label: "Messages refused for", seconds: (n) => s(n, "second", "seconds") },
    controls: { play: "Play", pause: "Pause", again: "Play again", skip: "Skip to the end", speed: "Speed", real: "Real time", fast: "4 times as fast", place: "Place in the round", second: (n) => `second ${n}`, choose: "Choose an attack", failed: "That round could not be loaded. The one before is still shown." },
    strip: { title: "Every second of the round", about: "The line falls while messages are refused. It breaks where nothing was written down for more than four seconds. The blue marks below are what the healer wrote.", attack: "attack" },
    events: {
      begin: "The round begins. A message leaves every two seconds.",
      refuses: "The server stops taking messages.",
      takes: "The server takes messages again.",
      failed: "The attack did not work.",
      end: "The round is over. The judge counts.",
      forged: (refused, accepted) => `${s(refused, "forged message is", "forged messages are")} refused, ${accepted} accepted.`,
      gap: (from, to) => `Nothing was written down between second ${from} and second ${to}.`,
    },
    healer: {
      Refused: (n) => `The healer sees ${n} refusals in a row.`,
      Wrong: (n) => `The healer sees ${n} wrong answers in a row.`,
      SwitchedOn: () => "The healer switches the server on again.",
      PutBack: () => "The healer puts the earlier version back.",
      Answering: () => "The healer gets the right answer again.",
      NoCause: () => "The healer finds nothing that it could put right.",
      Damaged: (n) => `The healer finds ${s(n, "record", "records")} changed.`,
      Restored: (n) => `The healer puts ${s(n, "record", "records")} back.`,
      Trouble: () => "The healer could not do one of its looks.",
      other: () => "The healer wrote a word that this page does not know.",
    },
    attacks: {
      off: { name: "Switch the server off", does: "The server may run no copy of itself. Every message is refused.", done: "The attack begins: switch the server off.", follows: "Takes it down. The healer has to notice, and switch it on." },
      broken: { name: "Release a broken version", does: "The next version goes live with a wrong setting, so it stores nothing.", done: "The attack begins: release a broken version.", follows: "Takes it down. The healer has to put the earlier version back." },
      record: { name: "Change a stored record", does: "One stored message is changed in the table.", done: "The attack begins: change a stored record.", follows: "Damages it. The healer has to find the record and put it back." },
      forged: { name: "Forge messages", does: "20 messages arrive with a wrong signature, with none, or changed after they were signed.", done: "The attack begins: send 20 forged messages.", follows: "Has to bounce off. Nothing to heal." },
      ten: { name: "Send everything ten times", does: "Each message arrives ten times.", done: "From the start, every message is sent ten times.", follows: "Has to bounce off: each is stored once. Nothing to heal." },
      other: { name: "Another attack", does: "This page does not know it.", done: "An attack that this page does not know.", follows: "This page does not know it." },
    },
    results: { survived: "The platform survived", won: "The attack won", unjudged: "Could not be judged", none: "No verdict yet" },
    verdict: ({ down, sent, stored }, seconds) => `${seconds ? `Messages were refused for ${s(down, "second", "seconds")}. ` : ""}${stored} of ${sent} are stored.`,
    why: {
      lost: "Messages were lost.", changed: "A stored record was wrong at the end.", twice: "A message was counted twice.", forged: "A forged message was stored.", unknown: "The table held something that nobody sent.", forged_accepted: "A forged message was accepted.", too_late: "Messages were still being refused 60 seconds after the attack or later.",
      not_ready: "The arena was not ready when the round was to begin.", steps_missing: "A part of the record is missing.", too_many: "The round sent more than it may.", too_slow: "The sender was too slow to see every second.", healer_died: "The healer broke off.", down_before: "The server was in trouble before the attack.", attack_failed: "The attack did not work.", unsteady: "Single messages were refused at the end, but never three in a row.", crowded: "Somebody else kept every copy of the server busy.", part_died: "A part of the arena died in the middle of the round.",
      other: "For a reason that this page does not know.",
    },
    diedEarly: "A part of the arena died, and nothing shows that the round began.",
    log: { title: "The round in words", caption: "Seconds since the round began. The healer's times come from its own clock.", second: "Second", what: "What happened" },
    list: { title: "The five attacks", lead: "Three do damage. Two have to bounce off." },
    tally: {
      title: "Every round so far",
      sum: (rounds, day) => `${s(rounds, "round", "rounds")} up to ${day}.`,
      results: (survived, won, unjudged) => `The platform survived ${s(survived, "time", "times")}. The attack won ${s(won, "time", "times")}. Could not be judged: ${unjudged}. For each attack, the stage shows the newest round that began.`,
      attack: "Attack", survived: "Survived", of: (some, all) => `${some} of ${all}`, down: "Most seconds refused", unmeasured: "not measured", each: "Each round, to download (JSON)",
    },
    group: {
      counts: (played, survived, won, unjudged) => `${s(played, "round", "rounds")}: ${survived} survived, ${won} won by the attack, ${unjudged} not judged`,
      unmeasured: (rounds) => `not measured in ${s(rounds, "round", "rounds")}`,
      lost: (messages, judged) => `Messages lost in ${s(judged, "judged round", "judged rounds")}: ${messages}`,
      noneJudged: "Messages lost: no round was judged",
    },
    proof: {
      title: "Check it yourself",
      list: ["The picture draws only what the parts wrote down while they worked. Where nothing was written for more than four seconds, it shows a gap.", "The healer is told the name of the round and nothing else. It may not read which attack was chosen.", "The judge reads the table itself and compares every field, except the time of arrival, with what has to be there."],
      file: "The round on the stage as the arena gives it out (JSON)", judge: "The judge's code", healer: "The healer's code", code: "All of the arena's code",
    },
    limits: {
      title: "What it does not show",
      list: ["You can start an attack yourself only while the arena is open, and only on the copy on AWS.", "These are five known attacks. A new one could still win.", "It is a copy. The live receivers are not touched, and their own way back is another one.", "A flood of requests is not among the attacks: AWS allows such tests only on special terms."],
    },
    live: {
      closed: "The arena is closed to visitors. What you see here are recordings of real rounds.",
      shut: "The arena is closed to visitors.",
      unreachable: "The arena cannot be reached, so it counts as closed. What you see here are recordings.",
      stale: "The news from the arena is old, so it counts as closed for now. What you see here are recordings, and the page asks again.",
      stuck: "The arena cannot start a round just now.",
      open: (n) => `The arena is open. Rounds left today for all visitors: ${n}.`,
      used: "Today's rounds are used up. The next one is possible from 00:00 UTC.",
      yours: "You have had your rounds for today: one address may start three. More from 00:00 UTC.",
      soon: (n) => `A new round can start in about ${s(n, "second", "seconds")}.`,
      running: "A round is running.",
      off: "The arena was closed to visitors just now. No round began.",
      trouble: "The arena did not start the round.",
      busy: "Somebody else was first. No new round began.",
      noAnswer: "No answer came back, so nobody here knows whether a round began. Nothing is sent again.",
      legend: "Start a live round",
      start: (attack) => `Start: ${attack}`,
      elsewhere: "A live round can be started only on the copy of this site on AWS, while the arena is open.",
      there: "Open this page on AWS",
      address: "The address of this round",
      watch: "Watch",
      now: "Live. This round runs now.",
      over: "The round is over. This is what was written down.",
      starting: "The round is starting. Nothing is written down yet.",
      unready: "The arena was not ready, so this round never began.",
      lost: "This round was lost: it ended without a verdict.",
      empty: "Nothing was written down of this round.",
      news: "News from the arena is late. The picture stays as it was last told, and the page asks again.",
      unknown: "No round of that name is known here. The round below is another one.",
      unfetched: "News of that round is late. The round below is another one. The page asks again.",
      unplayed: "That round never began, so there is nothing to play. The round below is another one.",
      show: "Recordings, 4 times as fast.",
      next: "Next attack",
    },
    noScript: "Without JavaScript the picture stands still. The round in words is below.",
  },
  es: {
    name: "La arena",
    hero: "Mira un ataque",
    title: "Túmbalo. Mira cómo vuelve.",
    lead: "Una copia del receptor en vivo funciona en AWS solo para que la ataquen. Un programa que no sabe qué ataque viene la vigila y arregla lo que encuentra roto. Otro cuenta después y dice quién ganó.",
    recording: (day) => `Grabación de una ronda real del ${day}.`,
    trial: "Datos de prueba. Esta ronda nunca ocurrió.",
    stations: { sender: "Emisor", server: "Servidor", store: "Almacén", healer: "Reparador" },
    server: { waits: "sin preguntar aún", takes: "acepta mensajes", refuses: "rechaza mensajes", missing: "nada anotado" },
    waiting: (n) => (n === 0 ? "ninguno espera" : s(n, "espera", "esperan")),
    accepted: (n, all) => `${n} de ${all} aceptados`,
    stored: (n, all) => `${n} de ${all} guardados, dice el juez`,
    silent: "no ha anotado nada",
    clock: { label: "Mensajes rechazados durante", seconds: (n) => s(n, "segundo", "segundos") },
    controls: { play: "Reproducir", pause: "Pausa", again: "Ver otra vez", skip: "Ir al final", speed: "Velocidad", real: "Tiempo real", fast: "4 veces más rápido", place: "Punto de la ronda", second: (n) => `segundo ${n}`, choose: "Elige un ataque", failed: "Esa ronda no se pudo cargar. Se sigue mostrando la anterior." },
    strip: { title: "Cada segundo de la ronda", about: "La línea cae mientras se rechazan mensajes. Se corta donde no se anotó nada durante más de cuatro segundos. Las marcas azules de abajo son lo que anotó el reparador.", attack: "ataque" },
    events: {
      begin: "Empieza la ronda. Cada dos segundos sale un mensaje.",
      refuses: "El servidor deja de aceptar mensajes.",
      takes: "El servidor vuelve a aceptar mensajes.",
      failed: "El ataque no funcionó.",
      end: "La ronda ha terminado. El juez cuenta.",
      forged: (refused, accepted) => `${s(refused, "mensaje falso rechazado", "mensajes falsos rechazados")}, ${s(accepted, "aceptado", "aceptados")}.`,
      gap: (from, to) => `No se anotó nada entre el segundo ${from} y el segundo ${to}.`,
    },
    healer: {
      Refused: (n) => `El reparador ve ${n} rechazos seguidos.`,
      Wrong: (n) => `El reparador ve ${n} respuestas erróneas seguidas.`,
      SwitchedOn: () => "El reparador vuelve a encender el servidor.",
      PutBack: () => "El reparador repone la versión anterior.",
      Answering: () => "El reparador recibe otra vez la respuesta correcta.",
      NoCause: () => "El reparador no encuentra nada que pueda arreglar.",
      Damaged: (n) => `El reparador encuentra ${s(n, "registro cambiado", "registros cambiados")}.`,
      Restored: (n) => `El reparador repone ${s(n, "registro", "registros")}.`,
      Trouble: () => "El reparador no pudo hacer una de sus comprobaciones.",
      other: () => "El reparador anotó una palabra que esta página no conoce.",
    },
    attacks: {
      off: { name: "Apagar el servidor", does: "El servidor no puede tener ninguna copia en marcha. Se rechaza cada mensaje.", done: "Empieza el ataque: apagar el servidor.", follows: "Lo tumba. El reparador tiene que notarlo y encenderlo." },
      broken: { name: "Publicar una versión rota", does: "La versión siguiente sale con un ajuste erróneo y no guarda nada.", done: "Empieza el ataque: publicar una versión rota.", follows: "Lo tumba. El reparador tiene que reponer la versión anterior." },
      record: { name: "Cambiar un registro guardado", does: "Se cambia en la tabla un mensaje ya guardado.", done: "Empieza el ataque: cambiar un registro guardado.", follows: "Lo daña. El reparador tiene que encontrar el registro y reponerlo." },
      forged: { name: "Falsificar mensajes", does: "Llegan 20 mensajes con una firma errónea, sin firma o cambiados después de firmarse.", done: "Empieza el ataque: enviar 20 mensajes falsos.", follows: "Tiene que rebotar. No hay nada que reparar." },
      ten: { name: "Enviar todo diez veces", does: "Cada mensaje llega diez veces.", done: "Desde el principio, cada mensaje se envía diez veces.", follows: "Tiene que rebotar: cada uno se guarda una vez. No hay nada que reparar." },
      other: { name: "Otro ataque", does: "Esta página no lo conoce.", done: "Un ataque que esta página no conoce.", follows: "Esta página no lo conoce." },
    },
    results: { survived: "La plataforma resistió", won: "Ganó el ataque", unjudged: "No se pudo juzgar", none: "Aún sin veredicto" },
    verdict: ({ down, sent, stored }, seconds) => `${seconds ? `Se rechazaron mensajes durante ${s(down, "segundo", "segundos")}. ` : ""}${stored} de ${sent} están guardados.`,
    why: {
      lost: "Se perdieron mensajes.", changed: "Un registro guardado estaba mal al final.", twice: "Un mensaje se contó dos veces.", forged: "Se guardó un mensaje falso.", unknown: "En la tabla había algo que nadie envió.", forged_accepted: "Se aceptó un mensaje falso.", too_late: "Aún se rechazaban mensajes 60 segundos después del ataque o más tarde.",
      not_ready: "La arena no estaba lista cuando debía empezar la ronda.", steps_missing: "Falta una parte de las anotaciones.", too_many: "La ronda envió más de lo que puede.", too_slow: "El emisor fue demasiado lento para ver cada segundo.", healer_died: "El reparador se interrumpió.", down_before: "El servidor ya fallaba antes del ataque.", attack_failed: "El ataque no funcionó.", unsteady: "Al final se rechazaron mensajes sueltos, pero nunca tres seguidos.", crowded: "Otra persona mantuvo ocupadas todas las copias del servidor.", part_died: "Una parte de la arena murió en mitad de la ronda.",
      other: "Por un motivo que esta página no conoce.",
    },
    diedEarly: "Una parte de la arena murió, y nada indica que la ronda llegara a empezar.",
    log: { title: "La ronda en palabras", caption: "Segundos desde que empezó la ronda. Los tiempos del reparador vienen de su propio reloj.", second: "Segundo", what: "Qué pasó" },
    list: { title: "Los cinco ataques", lead: "Tres hacen daño. Dos tienen que rebotar." },
    tally: {
      title: "Todas las rondas hasta ahora",
      sum: (rounds, day) => `${s(rounds, "ronda", "rondas")} hasta el ${day}.`,
      results: (survived, won, unjudged) => `La plataforma resistió ${s(survived, "vez", "veces")}. El ataque ganó ${s(won, "vez", "veces")}. Sin poder juzgar: ${unjudged}. Para cada ataque, el escenario muestra la ronda más reciente que llegó a empezar.`,
      attack: "Ataque", survived: "Superadas", of: (some, all) => `${some} de ${all}`, down: "Máximo de segundos con rechazo", unmeasured: "sin medir", each: "Cada ronda, para descargar (JSON)",
    },
    group: {
      counts: (played, survived, won, unjudged) => `${s(played, "ronda", "rondas")}: superadas ${survived}, ganadas por el ataque ${won}, sin juzgar ${unjudged}`,
      unmeasured: (rounds) => `sin medir en ${s(rounds, "ronda", "rondas")}`,
      lost: (messages, judged) => `Mensajes perdidos en ${s(judged, "ronda juzgada", "rondas juzgadas")}: ${messages}`,
      noneJudged: "Mensajes perdidos: no se juzgó ninguna ronda",
    },
    proof: {
      title: "Compruébalo tú",
      list: ["El dibujo muestra solo lo que las partes anotaron mientras trabajaban. Donde no se anotó nada durante más de cuatro segundos, muestra un hueco.", "Al reparador se le dice el nombre de la ronda y nada más. No puede leer qué ataque se eligió.", "El juez lee la tabla por sí mismo y compara cada campo, salvo la hora de llegada, con lo que tiene que haber."],
      file: "La ronda del escenario tal como la entrega la arena (JSON)", judge: "El código del juez", healer: "El código del reparador", code: "Todo el código de la arena",
    },
    limits: {
      title: "Lo que no demuestra",
      list: ["Solo puedes lanzar un ataque mientras la arena esté abierta, y solo en la copia en AWS.", "Son cinco ataques conocidos. Uno nuevo aún podría ganar.", "Es una copia. Los receptores en vivo no se tocan, y su propia vuelta atrás es otra.", "Una avalancha de peticiones no está entre los ataques: AWS permite esas pruebas solo con condiciones especiales."],
    },
    live: {
      closed: "La arena está cerrada para los visitantes. Lo que ves aquí son grabaciones de rondas reales.",
      shut: "La arena está cerrada para los visitantes.",
      unreachable: "No se puede llegar a la arena, así que cuenta como cerrada. Lo que ves aquí son grabaciones.",
      stale: "Las noticias de la arena son antiguas, así que por ahora cuenta como cerrada. Lo que ves aquí son grabaciones, y la página vuelve a preguntar.",
      stuck: "Ahora mismo la arena no puede empezar una ronda.",
      open: (n) => `La arena está abierta. Rondas que quedan hoy para todos los visitantes: ${n}.`,
      used: "Las rondas de hoy se han agotado. La próxima será posible desde las 00:00 UTC.",
      yours: "Ya has tenido tus rondas de hoy: desde una dirección se pueden empezar tres. Habrá más desde las 00:00 UTC.",
      soon: (n) => `Se podrá empezar una ronda nueva en unos ${s(n, "segundo", "segundos")}.`,
      running: "Hay una ronda en marcha.",
      off: "La arena se acaba de cerrar para los visitantes. No empezó ninguna ronda.",
      trouble: "La arena no empezó la ronda.",
      busy: "Otra persona llegó antes. No empezó ninguna ronda nueva.",
      noAnswer: "No llegó respuesta, así que aquí no se sabe si empezó una ronda. No se vuelve a enviar nada.",
      legend: "Empezar una ronda en directo",
      start: (attack) => `Empezar: ${attack}`,
      elsewhere: "Una ronda en directo solo se puede empezar en la copia de este sitio en AWS, mientras la arena esté abierta.",
      there: "Abrir esta página en AWS",
      address: "La dirección de esta ronda",
      watch: "Ver",
      now: "En directo. Esta ronda está en marcha.",
      over: "La ronda ha terminado. Esto es lo que quedó anotado.",
      starting: "La ronda está empezando. Aún no hay nada anotado.",
      unready: "La arena no estaba lista, así que esta ronda no llegó a empezar.",
      lost: "Esta ronda se perdió: terminó sin veredicto.",
      empty: "De esta ronda no se anotó nada.",
      news: "Las noticias de la arena se retrasan. El dibujo queda como se contó la última vez, y la página vuelve a preguntar.",
      unknown: "Aquí no se conoce ninguna ronda con ese nombre. La de abajo es otra.",
      unfetched: "Las noticias de esa ronda se retrasan. La de abajo es otra. La página vuelve a preguntar.",
      unplayed: "Esa ronda no llegó a empezar, así que no hay nada que reproducir. La de abajo es otra.",
      show: "Grabaciones, 4 veces más rápido.",
      next: "Siguiente ataque",
    },
    noScript: "Sin JavaScript el dibujo no se mueve. La ronda en palabras está más abajo.",
  },
  fr: {
    name: "L'arène",
    hero: "Regarder une attaque",
    title: "Faites-le tomber. Regardez-le revenir.",
    lead: "Une copie du récepteur en direct tourne sur AWS uniquement pour être attaquée. Un programme qui ne sait pas quelle attaque arrive la surveille et répare ce qu'il trouve cassé. Un autre compte ensuite et dit qui a gagné.",
    recording: (day) => `Enregistrement d'une vraie manche du ${day}.`,
    trial: "Données d'essai. Cette manche n'a jamais eu lieu.",
    stations: { sender: "Émetteur", server: "Serveur", store: "Stock", healer: "Réparateur" },
    server: { waits: "pas encore interrogé", takes: "accepte les messages", refuses: "refuse les messages", missing: "rien de noté" },
    waiting: (n) => (n === 0 ? "aucun en attente" : `${n} en attente`),
    accepted: (n, all) => `${n} sur ${all} acceptés`,
    stored: (n, all) => `${n} sur ${all} enregistrés, dit le juge`,
    silent: "n'a rien noté",
    clock: { label: "Messages refusés pendant", seconds: (n) => `${n} ${n < 2 ? "seconde" : "secondes"}` },
    controls: { play: "Lire", pause: "Mettre en pause", again: "Revoir", skip: "Aller à la fin", speed: "Vitesse", real: "Temps réel", fast: "4 fois plus vite", place: "Moment de la manche", second: (n) => `seconde ${n}`, choose: "Choisissez une attaque", failed: "Cette manche n'a pas pu être chargée. La précédente reste affichée." },
    strip: { title: "Chaque seconde de la manche", about: "La ligne tombe tant que des messages sont refusés. Elle s'interrompt là où rien n'a été noté pendant plus de quatre secondes. Les marques bleues en bas sont ce que le réparateur a noté.", attack: "attaque" },
    events: {
      begin: "La manche commence. Un message part toutes les deux secondes.",
      refuses: "Le serveur n'accepte plus les messages.",
      takes: "Le serveur accepte de nouveau les messages.",
      failed: "L'attaque n'a pas fonctionné.",
      end: "La manche est finie. Le juge compte.",
      forged: (refused, accepted) => `${refused} ${refused < 2 ? "faux message refusé" : "faux messages refusés"}, ${accepted} ${accepted < 2 ? "accepté" : "acceptés"}.`,
      gap: (from, to) => `Rien n'a été noté entre la seconde ${from} et la seconde ${to}.`,
    },
    healer: {
      Refused: (n) => `Le réparateur voit ${n} refus de suite.`,
      Wrong: (n) => `Le réparateur voit ${n} mauvaises réponses de suite.`,
      SwitchedOn: () => "Le réparateur rallume le serveur.",
      PutBack: () => "Le réparateur remet la version précédente.",
      Answering: () => "Le réparateur reçoit de nouveau la bonne réponse.",
      NoCause: () => "Le réparateur ne trouve rien qu'il puisse réparer.",
      Damaged: (n) => `Le réparateur trouve ${n} ${n < 2 ? "fiche modifiée" : "fiches modifiées"}.`,
      Restored: (n) => `Le réparateur rétablit ${n} ${n < 2 ? "fiche" : "fiches"}.`,
      Trouble: () => "Le réparateur n'a pas pu faire l'une de ses vérifications.",
      other: () => "Le réparateur a noté un mot que cette page ne connaît pas.",
    },
    attacks: {
      off: { name: "Éteindre le serveur", does: "Le serveur n'a plus droit à aucune copie de lui-même. Chaque message est refusé.", done: "L'attaque commence : éteindre le serveur.", follows: "Le fait tomber. Le réparateur doit le remarquer et le rallumer." },
      broken: { name: "Publier une version cassée", does: "La version suivante part avec un mauvais réglage et n'enregistre rien.", done: "L'attaque commence : publier une version cassée.", follows: "Le fait tomber. Le réparateur doit remettre la version précédente." },
      record: { name: "Modifier une fiche enregistrée", does: "Un message déjà enregistré est modifié dans la table.", done: "L'attaque commence : modifier une fiche enregistrée.", follows: "L'endommage. Le réparateur doit trouver la fiche et la rétablir." },
      forged: { name: "Falsifier des messages", does: "20 messages arrivent avec une mauvaise signature, sans signature, ou modifiés après avoir été signés.", done: "L'attaque commence : envoyer 20 faux messages.", follows: "Doit rebondir. Il n'y a rien à réparer." },
      ten: { name: "Tout envoyer dix fois", does: "Chaque message arrive dix fois.", done: "Depuis le début, chaque message est envoyé dix fois.", follows: "Doit rebondir : chacun est enregistré une fois. Il n'y a rien à réparer." },
      other: { name: "Une autre attaque", does: "Cette page ne la connaît pas.", done: "Une attaque que cette page ne connaît pas.", follows: "Cette page ne la connaît pas." },
    },
    results: { survived: "La plateforme a tenu", won: "L'attaque a gagné", unjudged: "Impossible à juger", none: "Pas encore de verdict" },
    verdict: ({ down, sent, stored }, seconds) => `${seconds ? `Des messages ont été refusés pendant ${down} ${down < 2 ? "seconde" : "secondes"}. ` : ""}${stored} sur ${sent} sont enregistrés.`,
    why: {
      lost: "Des messages ont été perdus.", changed: "Une fiche enregistrée était fausse à la fin.", twice: "Un message a été compté deux fois.", forged: "Un faux message a été enregistré.", unknown: "La table contenait quelque chose que personne n'a envoyé.", forged_accepted: "Un faux message a été accepté.", too_late: "Des messages étaient encore refusés 60 secondes après l'attaque ou plus tard.",
      not_ready: "L'arène n'était pas prête quand la manche devait commencer.", steps_missing: "Il manque une partie des notes.", too_many: "La manche a envoyé plus que permis.", too_slow: "L'émetteur a été trop lent pour voir chaque seconde.", healer_died: "Le réparateur s'est interrompu.", down_before: "Le serveur allait déjà mal avant l'attaque.", attack_failed: "L'attaque n'a pas fonctionné.", unsteady: "À la fin, des messages isolés ont été refusés, mais jamais trois de suite.", crowded: "Quelqu'un d'autre occupait toutes les copies du serveur.", part_died: "Une partie de l'arène est morte au milieu de la manche.",
      other: "Pour une raison que cette page ne connaît pas.",
    },
    diedEarly: "Une partie de l'arène est morte, et rien n'indique que la manche ait commencé.",
    log: { title: "La manche en mots", caption: "Secondes depuis le début de la manche. Les heures du réparateur viennent de sa propre horloge.", second: "Seconde", what: "Ce qui s'est passé" },
    list: { title: "Les cinq attaques", lead: "Trois font des dégâts. Deux doivent rebondir." },
    tally: {
      title: "Toutes les manches jusqu'ici",
      sum: (rounds, day) => `${s(rounds, "manche", "manches")} jusqu'au ${day}.`,
      results: (survived, won, unjudged) => `La plateforme a tenu ${survived} fois. L'attaque a gagné ${won} fois. Impossible à juger : ${unjudged}. Pour chaque attaque, la scène montre la manche la plus récente qui a commencé.`,
      attack: "Attaque", survived: "Tenues", of: (some, all) => `${some} sur ${all}`, down: "Maximum de secondes de refus", unmeasured: "non mesuré", each: "Chaque manche, à télécharger (JSON)",
    },
    group: {
      counts: (played, survived, won, unjudged) => `${played} ${played < 2 ? "manche" : "manches"} : tenues ${survived}, gagnées par l'attaque ${won}, non jugées ${unjudged}`,
      unmeasured: (rounds) => `non mesuré lors de ${rounds} ${rounds < 2 ? "manche" : "manches"}`,
      lost: (messages, judged) => `Messages perdus dans ${judged} ${judged < 2 ? "manche jugée" : "manches jugées"} : ${messages}`,
      noneJudged: "Messages perdus : aucune manche n'a été jugée",
    },
    proof: {
      title: "Vérifiez vous-même",
      list: ["L'image ne dessine que ce que les parties ont noté pendant leur travail. Là où rien n'a été noté pendant plus de quatre secondes, elle montre un trou.", "Le réparateur ne reçoit que le nom de la manche. Il n'a pas le droit de lire quelle attaque a été choisie.", "Le juge lit lui-même la table et compare chaque champ, sauf l'heure d'arrivée, avec ce qui doit s'y trouver."],
      file: "La manche sur scène telle que l'arène la fournit (JSON)", judge: "Le code du juge", healer: "Le code du réparateur", code: "Tout le code de l'arène",
    },
    limits: {
      title: "Ce que cela ne montre pas",
      list: ["Vous ne pouvez lancer une attaque vous-même que tant que l'arène est ouverte, et seulement sur la copie sur AWS.", "Ce sont cinq attaques connues. Une nouvelle pourrait encore gagner.", "C'est une copie. Les récepteurs en direct ne sont pas touchés, et leur propre retour en arrière est un autre.", "Une avalanche de requêtes ne fait pas partie des attaques : AWS n'autorise ces essais qu'à des conditions particulières."],
    },
    live: {
      closed: "L'arène est fermée aux visiteurs. Ce que vous voyez ici sont des enregistrements de vraies manches.",
      shut: "L'arène est fermée aux visiteurs.",
      unreachable: "L'arène ne peut pas être jointe, elle compte donc comme fermée. Ce que vous voyez ici sont des enregistrements.",
      stale: "Les nouvelles de l'arène sont anciennes, elle compte donc comme fermée pour l'instant. Ce que vous voyez ici sont des enregistrements, et la page redemande.",
      stuck: "Pour le moment, l'arène ne peut pas lancer de manche.",
      open: (n) => `L'arène est ouverte. Manches restantes aujourd'hui pour tous les visiteurs : ${n}.`,
      used: "Les manches d'aujourd'hui sont épuisées. La prochaine sera possible à partir de 00:00 UTC.",
      yours: "Vous avez eu vos manches pour aujourd'hui : une adresse peut en lancer trois. D'autres à partir de 00:00 UTC.",
      soon: (n) => `Une nouvelle manche pourra commencer dans environ ${n} ${n < 2 ? "seconde" : "secondes"}.`,
      running: "Une manche est en cours.",
      off: "L'arène vient d'être fermée aux visiteurs. Aucune manche n'a commencé.",
      trouble: "L'arène n'a pas lancé la manche.",
      busy: "Quelqu'un d'autre a été plus rapide. Aucune nouvelle manche n'a commencé.",
      noAnswer: "Aucune réponse n'est revenue, on ne sait donc pas ici si une manche a commencé. Rien n'est renvoyé.",
      legend: "Lancer une manche en direct",
      start: (attack) => `Lancer : ${attack}`,
      elsewhere: "Une manche en direct ne peut être lancée que sur la copie de ce site sur AWS, tant que l'arène est ouverte.",
      there: "Ouvrir cette page sur AWS",
      address: "L'adresse de cette manche",
      watch: "Regarder",
      now: "En direct. Cette manche est en cours.",
      over: "La manche est finie. Voici ce qui a été noté.",
      starting: "La manche démarre. Rien n'est encore noté.",
      unready: "L'arène n'était pas prête, cette manche n'a donc jamais commencé.",
      lost: "Cette manche est perdue : elle s'est terminée sans verdict.",
      empty: "Rien n'a été noté de cette manche.",
      news: "Les nouvelles de l'arène tardent. L'image reste telle qu'on l'a dite en dernier, et la page redemande.",
      unknown: "Aucune manche de ce nom n'est connue ici. Celle d'en dessous en est une autre.",
      unfetched: "Les nouvelles de cette manche tardent. Celle d'en dessous en est une autre. La page redemande.",
      unplayed: "Cette manche n'a jamais commencé, il n'y a donc rien à lire. Celle d'en dessous en est une autre.",
      show: "Des enregistrements, 4 fois plus vite.",
      next: "Attaque suivante",
    },
    noScript: "Sans JavaScript, l'image ne bouge pas. La manche en mots se trouve plus bas.",
  },
} satisfies Record<Lang, ArenaWords>);
