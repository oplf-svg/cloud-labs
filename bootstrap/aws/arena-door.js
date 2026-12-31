// The arena's public address (arena.tf). Two calls reach the door, both a GET from the site's pages: /start/<attack>, and
// /rounds/<ticket>, which tells of the one round that this ticket was given for. A browser says on such a call from which page it
// comes, and on an image, a link or a typed address it does not. The visitor's address is written behind a start here, so the door
// needs no header of the visitor's but that one. Everything else is answered here and calls no function: a ticket that is none as
// the door answers one that it does not know.
var ORIGINS = ["https://d1uid3ba1puocj.cloudfront.net", "https://oplf.dev", "https://aws.oplf.dev"];

function refused(status, description, body) {
  // With the header that lets the page read the refusal.
  return { statusCode: status, statusDescription: description, body: body, headers: { "access-control-allow-origin": { value: "*" }, "content-type": { value: "application/json" }, "cache-control": { value: "no-store" } } };
}

function handler(event) {
  var request = event.request;
  var origin = request.headers.origin ? request.headers.origin.value : "";
  if (request.method === "GET" && ORIGINS.indexOf(origin) >= 0) {
    if (/^\/start\/(off|broken|record|forged|ten)$/.test(request.uri)) {
      request.uri += "/" + event.viewer.ip;
      return request;
    }
    if (request.uri.indexOf("/rounds/") === 0) {
      return /^\/rounds\/[a-z0-9]{26}$/.test(request.uri) ? request : refused(404, "Not Found", '{"error": "round"}');
    }
  }
  return refused(403, "Forbidden", '{"error": "origin"}');
}
