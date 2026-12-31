// Every request comes through here first. Only the addresses of this site go on to the cache and the storage. Every other
// address turns into one that does not exist, so whoever makes up a million of them makes the storage answer once.
const addresses = [/* addresses */];

function handler(event) {
  const request = event.request;
  const asked = request.uri;

  if (addresses.includes(asked)) {
    request.uri = asked.endsWith('/') ? asked + 'index.html' : asked;
    return request;
  }
  if (addresses.includes(asked + '/')) return moved(asked + '/', request.querystring);
  if (asked.endsWith('/index.html')) {
    const folder = asked.slice(0, -'index.html'.length);
    if (addresses.includes(folder)) return moved(folder, request.querystring);
  }
  request.uri = '/-';
  return request;
}

// What the arena's page reads from its address goes along: a round's name in its one form, and show. Nothing else does.
function moved(address, query) {
  const kept = [];
  if (query.round && /^[0-9]{8}-[0-9]{6}-[a-z0-9]{6}$/.test(query.round.value)) kept.push('round=' + query.round.value);
  if (query.show) kept.push('show');
  const value = kept.length ? address + '?' + kept.join('&') : address;
  return { statusCode: 301, statusDescription: 'Moved Permanently', headers: { location: { value: value } } };
}
