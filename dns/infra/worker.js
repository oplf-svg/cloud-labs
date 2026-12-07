// A Worker of the front door (dns/README.md, "How each copy is reached"), one per copy that does not answer for the apex (Azure,
// Google). While its route is on the apex, it takes every request there and asks its copy for the same path and query at the
// copy's own name (env.ORIGIN, https://azure.<domain> or https://gcp.<domain>), because on the free plan nothing else may change
// the name Cloudflare asks a copy for, and these copies answer only for their own.
//
// It reads, and nothing more: GET and HEAD only. It sends on none of the visitor's cookies or credentials, adds no cookie, keeps
// nothing and logs nothing. It follows no redirect: a visitor sees the one the copy gave, kept on the apex if it was to the copy's
// own name. On the free plan the account's Workers may run 100,000 times a day; after that, until midnight UTC, the route answers
// Cloudflare's error 1027 or skips this Worker, as its mode says. Nothing is billed.

// What a visitor's browser may tell the copy: how to answer, and what it already has. Nothing that says who it is.
const PASSED = ["accept", "accept-encoding", "accept-language", "if-modified-since", "if-none-match", "range", "user-agent"];

export default {
  async fetch(request, env) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Only GET and HEAD.\n", { status: 405, headers: { allow: "GET, HEAD", "content-type": "text/plain; charset=utf-8" } });
    }
    const origin = new URL(env.ORIGIN);
    if (origin.protocol !== "https:" || origin.pathname !== "/" || origin.search || origin.username || origin.password) {
      return new Response("The front door is not set up.\n", { status: 500, headers: { "content-type": "text/plain; charset=utf-8" } });
    }
    const asked = new URL(request.url);
    // Path and query set on the copy's own address: never resolved against it, where "//other.host/" would leave it.
    const target = new URL(origin);
    target.pathname = asked.pathname;
    target.search = asked.search;
    const headers = new Headers();
    for (const name of PASSED) {
      const value = request.headers.get(name);
      if (value !== null) headers.set(name, value);
    }
    const answer = await fetch(target, { method: request.method, headers, redirect: "manual" });
    const out = new Headers(answer.headers);
    out.delete("set-cookie");
    // A redirect to the copy's own name stays on the apex: the visitor is sent to the same path here, not to the copy.
    const location = out.get("location");
    if (location !== null) {
      const to = new URL(location, target);
      // One leading slash only: "//other.host/" would send the visitor to another host.
      // The copy's own name over plain http too: the visitor stays on the apex, and on https.
      if (to.host === origin.host && (to.protocol === "https:" || to.protocol === "http:")) out.set("location", to.pathname.replace(/^\/+/, "/") + to.search + to.hash);
    }
    const empty = request.method === "HEAD" || [101, 204, 205, 304].includes(answer.status);
    return new Response(empty ? null : answer.body, { status: answer.status, statusText: answer.statusText, headers: out });
  },
};
