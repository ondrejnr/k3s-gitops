import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { once } from 'node:events';
import { createApp } from './server.mjs';

let server;
let base;

before(async () => {
  server = createApp({ version: '1.0.0', revision: 'test-commit' });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  base = `http://127.0.0.1:${server.address().port}`;
});

after(() => new Promise(resolve => server.close(resolve)));

test('health endpoint is ready', async () => {
  const response = await fetch(`${base}/healthz`);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { status: 'ok' });
});

test('release endpoint reports the built version and revision', async () => {
  const response = await fetch(`${base}/demo/version.json`);
  const release = await response.json();
  assert.equal(release.version, '1.0.0');
  assert.equal(release.revision, 'test-commit');
  assert.ok(release.hostname);
  assert.equal(response.headers.get('cache-control'), 'no-store');
});

test('demo page exposes the release', async () => {
  const response = await fetch(`${base}/demo`);
  assert.equal(response.status, 200);
  assert.match(response.headers.get('content-type'), /text\/html/);
  assert.match(await response.text(), /v1\.0\.0/);
});

test('HEAD returns no response body', async () => {
  const response = await fetch(`${base}/healthz`, { method: 'HEAD' });
  assert.equal(response.status, 200);
  assert.equal(await response.text(), '');
});

test('unknown routes and unsupported methods are rejected', async () => {
  assert.equal((await fetch(`${base}/missing`)).status, 404);
  const response = await fetch(`${base}/demo`, { method: 'POST' });
  assert.equal(response.status, 405);
  assert.equal(response.headers.get('allow'), 'GET, HEAD');
});