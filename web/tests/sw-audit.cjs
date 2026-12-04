const assert = require('node:assert/strict');
const { test } = require('node:test');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

function worker(online = false) {
  const handlers = {};
  const cacheNames = new Set(['kickodds-v1', 'kickodds-v2', 'kickodds-v3', 'other-app-v1']);
  const entries = new Map([['/', new Response('<html>offline</html>', { headers: { 'Content-Type': 'text/html' } })]]);
  const cache = {
    addAll: async (urls) => urls.forEach((url) => entries.set(url, new Response(url))),
    match: async (request) => entries.get(typeof request === 'string' ? request : request.url),
    put: async (request, response) => entries.set(request.url, response),
  };
  const fetch = async () => { if (!online) throw new TypeError('offline'); return new Response('network'); };
  vm.runInNewContext(readFileSync('public/sw.js', 'utf8'), {
    self: { location: { origin: 'https://kickodds.test' }, addEventListener: (type, fn) => { handlers[type] = fn; }, skipWaiting() {}, clients: { claim() {} } },
    caches: { open: async () => cache, match: cache.match, keys: async () => [...cacheNames], delete: async key => cacheNames.delete(key) }, URL, fetch,
  });
  return {
    entries, cacheNames,
    async activate() {
      let pending;
      handlers.activate({ waitUntil: promise => { pending = promise; } });
      await pending;
    },
    async request(path, mode = 'cors', headers = {}) {
      let response;
      const pending = [];
      handlers.fetch({ request: { method: 'GET', url: `https://kickodds.test${path}`, mode, headers: new Headers(headers) }, respondWith: (p) => { response = p; }, waitUntil: (p) => pending.push(p) });
      const result = response ? await response : await fetch();
      await Promise.all(pending);
      return result;
    },
  };
}

test('activation evicts stale claims while keeping current and unrelated caches', async () => {
  const sw = worker();
  await sw.activate();
  assert.deepEqual([...sw.cacheNames].sort(), ['kickodds-v3', 'other-app-v1']);
});

test('offline navigation gets shell, never JS/API/RSC requests', async () => {
  const sw = worker();
  assert.match(await (await sw.request('/match/123', 'navigate')).text(), /offline/);
  for (const path of ['/_next/static/chunk.js', '/api/health', '/?_rsc=123']) {
    await assert.rejects(sw.request(path), /offline/);
  }
  await assert.rejects(sw.request('/', 'cors', { RSC: '1' }), /offline/);
});

test('successful dynamic requests cannot grow shell cache', async () => {
  const sw = worker(true);
  for (let i = 0; i < 50; i++) {
    await sw.request(`/match/${i}`, 'navigate');
    await sw.request(`/api/matches?page=${i}`);
  }
  assert.ok(sw.entries.size <= 5, `unbounded cache: ${sw.entries.size}`);
});
