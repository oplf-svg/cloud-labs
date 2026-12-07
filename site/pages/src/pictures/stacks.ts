// Reads the Terraform stacks, for the pictures: which providers each names, and where it keeps its state. Providers and
// backends that are not on these lists stop the build, so that a stack never counts as one cloud's without being read.

export interface Stack {
  /** Its folder, from the repo's root, such as site/infra/aws. */
  folder: string;
  /** The cloud of each provider it names, and of its state, in the order of the given clouds. */
  clouds: string[];
  /** Where its state is kept: the backend's type, or null where it is given only when the stack is set up. */
  state: string | null;
}

/** The cloud of each provider, by its source. null: it belongs to no cloud. */
export const PROVIDERS: Record<string, string | null> = {
  "hashicorp/aws": "aws",
  "hashicorp/azurerm": "azure",
  "Azure/azapi": "azure",
  "hashicorp/google": "gcp",
  "hashicorp/random": null,
  // The domain's zone (dns/infra): Cloudflare is not one of the clouds, so its resources count for none.
  "cloudflare/cloudflare": null,
};
/** The cloud of each place for state. */
export const BACKENDS: Record<string, string> = { s3: "aws", azurerm: "azure", gcs: "gcp" };
/** The cloud of each provider by its local name, as provider blocks, resources and data sources name it. null: of no cloud. */
export const NAMES: Record<string, string | null> = { aws: "aws", azurerm: "azure", azapi: "azure", google: "gcp", random: null, cloudflare: null };

function fail(folder: string, what: string): never {
  throw new Error(`${folder}: ${what}, which the pictures cannot read`);
}

/** One stack from its files (name → text). `clouds` are the ids of the clouds, as in clouds.json. */
export function readStack(folder: string, files: Record<string, string>, clouds: string[]): Stack {
  const found = new Set<string>();
  const backends: string[] = [];
  const written: string[] = [];
  for (const [name, text] of Object.entries(files)) {
    const lines = text.split("\n").filter((line) => !/^\s*(?:#|\/\/)/.test(line));
    const code = lines.join("\n");
    for (const hit of code.matchAll(/\bsource\s*=\s*"([^"]+)"/g)) {
      const source = hit[1]!;
      if (!(source in PROVIDERS)) fail(folder, `the provider ${source} in ${name}`);
      const cloud = PROVIDERS[source];
      if (cloud) found.add(cloud);
    }
    // A provider block, a resource or a data source reaches its provider's cloud by its name alone, even without a source:
    // Terraform finds hashicorp/<name> by itself. [ \t]*, not \s*: with the flag m, \s* would run across empty lines.
    const local = (word: string, what: string) => {
      if (!(word in NAMES)) fail(folder, `the ${what} in ${name}`);
      const cloud = NAMES[word];
      if (cloud) found.add(cloud);
    };
    for (const hit of code.matchAll(/^[ \t]*provider[ \t]+"([^"]+)"/gm)) local(hit[1]!, `provider block ${hit[1]}`);
    for (const hit of code.matchAll(/^[ \t]*(resource|data|ephemeral)[ \t]+"([a-z0-9]+)_([a-z0-9_]+)"/gm)) {
      // The state of another stack, read where it is kept: that place counts as well.
      if (hit[1] === "data" && hit[2] === "terraform" && hit[3] === "remote_state") continue;
      local(hit[2]!, `${hit[1]} ${hit[2]}_${hit[3]}`);
    }
    if (/^[ \t]*(?:resource|data|ephemeral)[ \t]+"[^"]*"/m.test(code.replace(/^[ \t]*(?:resource|data|ephemeral)[ \t]+"[a-z0-9]+_[a-z0-9_]+"/gm, ""))) fail(folder, `a resource of a form that it does not read in ${name}`);
    for (const hit of code.matchAll(/\bbackend[ \t]*=[ \t]*"([^"]+)"/g)) {
      if (!(hit[1]! in BACKENDS)) fail(folder, `the backend ${hit[1]} of another stack's state in ${name}`);
      found.add(BACKENDS[hit[1]!]!);
    }
    if (/^[ \t]*module[ \t]+"/m.test(code)) fail(folder, `a module in ${name}`);
    // A provisioner runs a command, and a backend can be pointed at another cloud's address: neither is read.
    if (/^[ \t]*provisioner[ \t]+"/m.test(code)) fail(folder, `a provisioner in ${name}`);
    if (/^[ \t]*endpoints?[ \t]*=/m.test(code)) fail(folder, `an endpoint of its own in ${name}`);
    // The site's stacks name their backend in their terraform block. The bootstrap's write theirs from an output, a block that
    // stands deeper in, into backend.tf, which git ignores; where that file is there too, both have to say the same.
    for (const hit of code.matchAll(/^([ \t]*)backend[ \t]+"([^"]+)"/gm)) {
      if (!(hit[2]! in BACKENDS)) fail(folder, `the backend ${hit[2]} in ${name}`);
      (hit[1]!.length === 2 ? backends : written).push(hit[2]!);
    }
  }
  if (backends.length > 1 || written.length > 1) fail(folder, "two backends");
  if (backends[0] && written[0] && backends[0] !== written[0]) fail(folder, "a backend that differs from the one it writes");
  const state = backends[0] ?? written[0] ?? null;
  if (state) found.add(BACKENDS[state]!);
  return { folder, clouds: clouds.filter((cloud) => found.has(cloud)), state };
}

/** The stacks of the repo, from every .tf file by its path from the repo's root, such as site/infra/aws/main.tf. */
export function readStacks(files: Record<string, string>, clouds: string[]): Stack[] {
  const folders = new Map<string, Record<string, string>>();
  for (const [path, text] of Object.entries(files)) {
    const at = path.lastIndexOf("/");
    const folder = path.slice(0, at);
    folders.set(folder, { ...folders.get(folder), [path.slice(at + 1)]: text });
  }
  return [...folders.entries()].toSorted(([a], [b]) => (a < b ? -1 : 1)).map(([folder, own]) => readStack(folder, own, clouds));
}
