import type { Cloud, KeylessWords } from "../pictures/keyless.ts";
import type { Words } from "@recorder/core";
import type { Event, Result, SlotState, State } from "../live/feed.ts";
import type { Holds, Stage } from "./stage.ts";

export { STAGES, type Stage } from "./stage.ts";

export const LANGS = ["en", "es", "fr"] as const;
export type Lang = (typeof LANGS)[number];
/** The same text in every language. Leaving one out does not compile. */
export type Text = Record<Lang, string>;

export const DOORS = ["backend", "frontend", "cloud", "data", "ai", "security", "agents", "leadership"] as const;
export type Door = (typeof DOORS)[number];

export interface Link {
  href: string;
  text: Text;
  /** The cloud that it leads to, which gives it that cloud's colour. */
  cloud?: string;
}

export interface Claim {
  id: string;
  doors: Door[];
  project: string;
  /** Where it has to hold. How far it is follows from that, from its evidence and from what was recorded, see stage.ts. */
  holds: Holds;
  /** A few words that tell this claim apart, as the text of the link to it. */
  name: Text;
  signed?: true;
  often?: { kind: string; times: number; checks: string[] };
  seen?: { kind: string; checks: string[]; got: string };
  claim: Text;
  /** What the proof does not cover. */
  limit?: Text;
  evidence: Link[];
}

export interface Note {
  slug: string;
  date: string;
  title: Text;
  summary: Text;
  happened: Text[];
  silent: Text;
  now: Text;
  evidence: Link[];
}

export interface SiteWords {
  language: string;
  title: string;
  description: (clouds: string) => string;
  skip: string;
  menu: string;
  languages: string;
  home: string;
  nav: { glance: string; proof: string; notes: string; how: string; live: string; who: string };
  live: {
    title: string; lead: string; privacy: string; receivers: { cloud: string; at: string }; noscript: string; full: string; unknownWorkflow: string; otherWorkflow: string; utc: string;
    /** A copy kept with the site, and GitHub's own answer, each with its time. */
    copy: (time: string) => string; asked: (time: string) => string;
    /** L1: an answer of this copy's own receiver, and which of the two the page shows. */
    heard: (time: string) => string;
    /** Under a receiver's answer: it knows only what its own cloud heard while it was on, from its oldest run (null: none yet). */
    since: (oldest: string | null) => string; source: { receiver: (host: string) => string; github: string; fallback: (why: string) => string };
    refused: (why: string, next: string) => string; why: { limit: string; network: string; answer: string };
    feed: { title: string; lead: string; workflow: string; how: string; result: string; started: string; took: string; open: string };
    events: Record<Event, string>; byDeploy: string; results: Record<Result, string>; states: Record<State, string>;
    attempt: (n: number) => string; took: (minutes: number) => string; late: (minutes: number) => string;
    expected: { title: string; lead: string; due: string; workflow: string; what: string };
    slots: { started: (late: string) => string } & Record<Exclude<SlotState, "started">, string>;
    off: (workflow: string, state: string) => string; change: (workflow: string, result: string) => string;
  };
  /** Before the owner's name, on every page. */
  by: string;
  hero: { flag: string; quiet: string; loud: string; who: (name: string, clouds: string) => string; lead: (clouds: string) => string; proof: string; how: string; glance: string };
  recorder: {
    title: string; lead: string; builtWith: string;
    /** With {kb} and {ms}. */
    measured: string;
    needsScript: string; failed: string; list: string;
    /** The runs on file are named by their numbers and days: newer ones may have come since. */
    runs: (first: number, last: number) => string; runName: (n: number, date: string) => string;
    first: string; firstAbout: (clouds: string) => string; latest: string; latestAbout: (verdict: string, clouds: string, run: string) => string;
    example: string; exampleAbout: string; attack: string; attackAbout: string;
    player: Words;
    results: { in: string; refused: string; confirmed: string; empty: string };
    /** In the site's own words, for a line that no run said: the importers write one when a run ended before it said anything, and when a deploy asked no address. */
    unsaid: { ended: string; off: string; none: string };
    /** A wrong answer: what came, and how the sentence ends with what should have come. */
    got: { allowed: string; denied: string; yes: string; "nothing there": string; error: string };
    wanted: { allowed: string; denied: string; yes: string; "nothing there": string };
  };
  score: {
    title: (run: string) => string; lead: string; cloud: string; checks: string; in: string; refused: string; empty: string; wrong: string; answer: string; open: string; note: string;
    verdict: (checks: number, wrong: number) => string;
  };
  doors: { title: string; lead: string; names: Record<Door, string>; lines: Record<Door, string>; count: (counts: Record<Stage, number>) => string };
  notes: { title: string; lead: string; happened: string; silent: string; now: string; evidence: string; all: string };
  proof: {
    title: string; lead: string; filter: string; everyone: string; stages: Record<Stage, string>; about: Record<Exclude<Stage, "planned">, string>;
    on: (clouds: string) => string; failed: (clouds: string) => string; notYet: (clouds: string) => string;
    limit: string; evidence: string; project: string; none: string;
    machines: { before: string; after: string }; night: { asOf: string; run: string; jobs: string };
    runs: { title: (signIn: string) => string; lead: string; newer: (last: number) => string; list: string; run: (n: number) => string; open: string };
    /** /proof/ 1: the count at each stage, a link to each claim, the lines that its stage stands on, what changed, the older runs. */
    tally: string; link: string; lines: (n: number) => string; at: (cloud: string, date: string) => string;
    changed: {
      title: (since: string) => string;
      lead: string;
      none: string;
      moved: (from: string, to: string) => string;
      /** Beside a claim that moved only because a cloud's copy was first asked after the day that "changed" counts from. */
      counted: (cloud: string, from: string, before: string) => string;
    };
    older: (n: number) => string;
    /** /proof/ 4: the date of the newest run on file of each kind, and a warning when one is more than some days old. */
    asOf: { title: string; kinds: Record<"signIn" | "deploy" | "receiver", string>; none: string; old: (days: number) => string; stale: string;
      /** When GitHub's clock is asked to import, from import.yml: the day of the week and the time in UTC. */
      at: (day: string, time: string) => string;
      limit: (when: string) => string;
    };
  };
  how: {
    title: string; lead: string;
    contents: string;
    /** What a door says that hides the long form of a picture. */
    /** Each stands after the name of its part and a colon. */
    behind: { table: string; links: string };
    keys: {
      title: string; text: string[]; tiers: { name: string; who: string; can: string; state: "tested" | "used" }[]; tested: string; used: string;
      /** A1: how GitHub reaches each cloud without a key, drawn from the subjects and the bootstrap's code. */
      picture: KeylessWords & {
        lead: string; label: Record<Cloud, string>; table: { repo: string; environment: string } & Record<Cloud, string>; limits: string;
      };
    };
    agents: { title: string; text: string[]; rules: string[] };
    ai: { title: string; text: string[] };
    builds: { title: string; text: string[]; build: string; size: string; tests: string; same: string };
    places: { title: string; built: (clouds: string, one: boolean) => string; compare: string; plan: string; copy: (cloud: string) => string; list: string; off: (cloud: string) => string; firstSeen: (cloud: string) => string; ignores: (cloud: string) => string };
    /** The front door at the domain itself, the ways compared to keep it up, and each copy's own name (front.ts). */
    front: {
      title: string; lead: (domain: string) => string; prices: string; notYet: string; way: string; month: string; fits: string; chosen: string;
      step: (n: number) => string; compared: string; source: string; names: (domain: string) => string;
    };
    /** A2: the jobs of the night and of the site's run, drawn from the workflow files. */
    run: {
      title: string; lead: string; night: (times: string) => string; site: string; approval: string; gate: (hours: number) => string;
      table: { job: string; workflow: string; needs: string; environment: string; approval: string; cloud: string; gate: string };
      yes: string; no: string; files: string; joined: (count: number) => string;
    };
    /** B1 and B2: the nights by GitHub's clock, from nights.json and the start times in nightly-destroy.yml. */
    nights: {
      title: string; lead: string; asOf: (day: string) => string; late: (minutes: number) => string; ok: string; red: (jobs: number) => string;
      none: string; notYet: string; unknown: string; axis: string; limits: string; older: (days: number) => string;
      table: { day: string; due: string; came: string; late: string; result: string };
      result: (said: string, jobs: string) => string;
    };
    /** A5: each cloud stands alone, drawn from the workflows, the stacks and stacks.json. */
    alone: {
      title: string; lead: string; limits: string; none: string; state: (backend: string) => string; order: (later: string, earlier: string) => string;
      /** The stacks whose deploy is in none of this repo's workflows yet. */
      waiting: (stacks: string) => string;
      table: { cloud: string; state: string; stacks: string; jobs: string };
    };
    /** A3: what lives on each cloud, drawn from the Terraform code. */
    map: {
      title: string; lead: string; kind: { storage: string; site: string; app: string; access: string; watch: string; other: string };
      stays: string; destroyed: string; unlisted: string; byHand: string; trust: (branch: string) => string; tier: (tier: string, environment: string, approved: boolean) => string;
      money: string; limits: string;
      table: { summary: (cloud: string) => string; resource: string; stack: string; kind: string; settings: string; part: string };
      /** The blueprint of each cloud: actors, stages, layers, platform and numbered links. */
      actor: { visitor: string; github: string; owner: string };
      account: { aws: string; azure: string; gcp: string };
      /** A project of the Google showcase, apart from the others, and the day by which it is deleted. */
      showcase: (project: string, until: string) => string;
      region: (where: string) => string; settingsIn: (where: string) => string;
      layer: { delivery: string; compute: string; data: string };
      platform: { identity: string; state: string; cost: string; monitoring: string; other: string };
      platformTitle: string; approval: string; resources: (n: number) => string; byDeploy: string;
      label: { tls: string; viewer: string; origin: string; oidc: string; approves: string; uploads: string; state: (algorithm: string) => string; entra: string };
      steps: string; evidence: string; noLabel: string;
      /** Under the blueprints, before a link to third-party.txt. */
      icons: string;
      /** Under the blueprint that draws the live feed's database on Azure: who its firewall lets in (live/deploy/deploy.py, FIREWALL). */
      database: string;
    };
    rules: { title: string; list: string[] };
  };
  who: { title: string; first: (name: string) => string; portfolio: string; lead: (name: string) => string; line: string; mine: { title: string; list: string[] }; claude: { title: string; list: string[] }; code: { title: string; repositories: string; licence: string }; reach: string };
  /** The page that shows in a minute what the owner can do, and where each thing is proven (glance.ts holds its rows). */
  /** /hands-off/: how far the software repairs itself. The numbers come from evidence/repairs.json. */
  handsoff: {
    name: string; title: string; lead: string; link: string;
    asOf: (day: string) => string;
    table: { caption: (since: string) => string; trouble: string; seen: string; alone: string; not: string; open: string; nothing: string };
    rows: {
      release: { name: string; about: (where: string) => string };
      lost: { name: string; about: string }; packages: { name: string; about: string }; other: { name: string; about: string }; code: { name: string; about: string }; updates: { name: string; about: string };
    };
    behind: { title: string; none: string; kinds: Record<"release" | "lost-events" | "package-notice" | "not-arrived" | "undone" | "undo-failed" | "live-differs" | "once-broken" | "firewall-open" | "zone-wrong" | "waits-for-owner" | "not-approved" | "did-not-run" | "silent-elsewhere" | "red-elsewhere" | "behind-main" | "resend-broken" | "not-restarted" | "unknown", string>; states: { alone: string; not: string; open: string }; open: string; issues: string; runsOn: (cloud: string) => string };
    rehearsals: { title: string; lead: string; count: string; alone: string; numbered: (n: number, cloud: string) => string; fails: { arrival: string; deploy: string }; after: (seconds: number) => string; not: string; approved: string; run: string; issue: string; limit: string };
    undo: { title: string; text: string[]; has: (clouds: string) => string; google: (day: string) => string };
    person: { title: string; list: string[] };
    counted: { title: string; list: string[]; byHand: (all: number, hand: number) => string; study: string; data: string; importer: string; watcher: string };
  };
  glance: {
    title: string; lead: string;
    who: { title: string };
    live: { title: string; lead: string; check: string };
    skills: { title: string; lead: string; skill: string; done: string; evidence: string };
    claims: {
      title: string;
      /** How many claims stand at each stage, of how many, counted from the runs on file. */
      stand: (n: { proven: number; shown: number; rehearsed: number; planned: number }, all: number) => string;
      /** The newest run that the count rests on. */
      asOf: (day: string) => string;
      all: string;
    };
    building: { title: string; lead: string };
    made: { title: string };
  };
  footer: { part: (name: string) => string; text: string; served: (clouds: string) => string; source: string };
  missing: { title: string; text: string; back: string };
}
