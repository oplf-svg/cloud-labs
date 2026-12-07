// The front door's Worker against a pretended copy on Azure: nothing real is called. node --test worker.test.mjs
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import worker from "./worker.js";

const ENV = { ORIGIN: "https://azure.example.com" };
const real = globalThis.fetch;
let asked = [];

function copy(status = 200, headers = { "x-copy": "azure", "set-cookie": "a=b", "content-type": "text/plain" }, body = "files\n") {
  globalThis.fetch = async (url, init) => {
    asked.push({ url: String(url), init });
    return new Response(init.method === "HEAD" ? null : body, { status, headers });
  };
}

afterEach(() => {
  globalThis.fetch = real;
  asked = [];
});

test("it asks the copy on Azure for the same path and query, and answers with what it said", async () => {
  copy();
  const answer = await worker.fetch(new Request("https://example.com/en/claims/?a=1&b=2"), ENV);
  assert.equal(asked[0].url, "https://azure.example.com/en/claims/?a=1&b=2");
  assert.equal(answer.status, 200);
  assert.equal(await answer.text(), "files\n");
  assert.equal(answer.headers.get("x-copy"), "azure");
});

test("no cookie goes either way, and nothing that says who the visitor is", async () => {
  copy();
  const request = new Request("https://example.com/", {
    headers: { cookie: "session=1", authorization: "Bearer x", "x-forwarded-for": "192.0.2.1", accept: "text/html", "if-none-match": '"1"' },
  });
  const answer = await worker.fetch(request, ENV);
  const sent = asked[0].init.headers;
  assert.equal(sent.get("cookie"), null);
  assert.equal(sent.get("authorization"), null);
  assert.equal(sent.get("x-forwarded-for"), null);
  assert.equal(sent.get("accept"), "text/html");
  assert.equal(sent.get("if-none-match"), '"1"');
  assert.equal(answer.headers.get("set-cookie"), null);
});

test("only GET and HEAD reach the copy", async () => {
  copy();
  for (const method of ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"]) {
    const answer = await worker.fetch(new Request("https://example.com/", { method, body: method === "OPTIONS" ? null : "x" }), ENV);
    assert.equal(answer.status, 405, method);
  }
  assert.equal(asked.length, 0);
  const head = await worker.fetch(new Request("https://example.com/files.txt", { method: "HEAD" }), ENV);
  assert.equal(head.status, 200);
  assert.equal(asked[0].init.method, "HEAD");
});

test("a redirect of the copy is passed on, not followed, and kept on the apex if it was to the copy's own name", async () => {
  copy(301, { location: "https://azure.example.com/en/?a=1" }, "");
  const answer = await worker.fetch(new Request("https://example.com/"), ENV);
  assert.equal(asked[0].init.redirect, "manual");
  assert.equal(answer.status, 301);
  assert.equal(answer.headers.get("location"), "/en/?a=1");
  copy(308, { location: "/en/" }, "");
  assert.equal((await worker.fetch(new Request("https://example.com/en"), ENV)).headers.get("location"), "/en/");
  copy(301, { location: "https://azure.example.com//attacker.example/x" }, "");
  assert.equal((await worker.fetch(new Request("https://example.com/"), ENV)).headers.get("location"), "/attacker.example/x");
  copy(302, { location: "http://azure.example.com/en/" }, "");
  assert.equal((await worker.fetch(new Request("https://example.com/"), ENV)).headers.get("location"), "/en/");
  copy(302, { location: "https://other.example/x" }, "");
  assert.equal((await worker.fetch(new Request("https://example.com/"), ENV)).headers.get("location"), "https://other.example/x");
});

test("an answer without a body, 304 included, passes", async () => {
  globalThis.fetch = async (url, init) => {
    asked.push({ url: String(url), init });
    const answer = new Response(null, { status: 200, headers: { etag: '"1"' } });
    Object.defineProperty(answer, "status", { value: 304 });
    Object.defineProperty(answer, "body", { value: new ReadableStream() });
    return answer;
  };
  const answer = await worker.fetch(new Request("https://example.com/", { headers: { "if-none-match": '"1"' } }), ENV);
  assert.equal(answer.status, 304);
  assert.equal(answer.headers.get("etag"), '"1"');
});

test("a path cannot take it to another host", async () => {
  copy();
  for (const path of ["//attacker.example/x", "/..//attacker.example/", "/%2F%2Fattacker.example/"]) {
    await worker.fetch(new Request(`https://example.com${path}`), ENV);
  }
  for (const { url } of asked) assert.equal(new URL(url).host, "azure.example.com", url);
});

test("an origin that is not a bare https name is refused", async () => {
  copy();
  for (const ORIGIN of ["http://azure.example.com", "https://azure.example.com/x", "https://u:p@azure.example.com", "https://azure.example.com/?q"]) {
    const answer = await worker.fetch(new Request("https://example.com/"), { ORIGIN });
    assert.equal(answer.status, 500, ORIGIN);
  }
  assert.equal(asked.length, 0);
});
