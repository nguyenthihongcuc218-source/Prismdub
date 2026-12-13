// Exercise the actual app functions in an isolated runtime, without paid APIs.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../yanyi_app/web/app.js'), 'utf8');
const section = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));

function runtime(extra = {}) {
  const timers = new Map();
  let id = 0;
  const context = vm.createContext({
    AbortController, SyntaxError, CustomEvent: class {},
    setTimeout(fn) { timers.set(++id, fn); return id; },
    clearTimeout(key) { timers.delete(key); },
    ...extra,
  });
  return { context, timers };
}

test('GET timeout rejects and clears its timer; POST has no read timeout', async () => {
  const { context, timers } = runtime({
    fetch: (_url, options) => new Promise((_resolve, reject) => {
      options.signal.addEventListener('abort', () => reject(new Error('aborted')));
    }),
  });
  vm.runInContext(section('async function api(', '\nfunction fillSelect'), context);
  const request = context.api('/api/job');
  assert.equal(timers.size, 1);
  [...timers.values()][0]();
  await assert.rejects(request, /超时/);
  assert.equal(timers.size, 0);
  context.fetch = async () => ({ ok: true, json: async () => ({ ok: true }) });
  assert.equal((await context.api('/api/import', { method: 'POST' })).ok, true);
  assert.equal(timers.size, 0);
});

test('invalid JSON is a visible failure rather than a successful empty state', async () => {
  const { context } = runtime({ fetch: async () => ({ ok: true, json: async () => { throw new SyntaxError(); } }) });
  vm.runInContext(section('async function api(', '\nfunction fillSelect'), context);
  await assert.rejects(context.api('/api/job'), /格式异常/);
});

test('stable progress avoids full bootstrap; phase changes refresh immediately', async () => {
  let phase = 'dubbing';
  let bootCalls = 0;
  let readyCalls = 0;
  const { context } = runtime({
    state: { data: { product: {} } },
    api: async (url) => {
      if (url === '/api/bootstrap') { bootCalls++; return {}; }
      return { queue: { active: 1, jobs: [{ id: 'a', phase }] } };
    },
    renderQueue() {}, renderDesk() {}, renderGoodlineQuota() {}, applyBootstrap() {},
    isDeskView: () => false, isMakerView: () => false, isDubView: () => true,
    canvasBusy: () => false, setBackendOffline() {},
    refreshReadyAssets: async () => { readyCalls++; },
    window: { dispatchEvent() {} },
  });
  vm.runInContext(section('let wasBusy = false;', '\nwindow.addEventListener("beforeunload"'), context);
  for (let i = 0; i < 10; i++) await context.loop();
  assert.equal(bootCalls, 1);
  assert.equal(readyCalls, 9);
  phase = 'awaiting_edit';
  await context.loop();
  assert.equal(bootCalls, 2);
  assert.equal(readyCalls, 9);
});

test('visibility changes cannot start a second loop during an in-flight request', async () => {
  let finish;
  let listener;
  let calls = 0;
  const { context, timers } = runtime({
    document: { hidden: false, addEventListener(_event, fn) { listener = fn; } },
    loop: () => { calls++; return new Promise(resolve => { finish = resolve; }); },
  });
  vm.runInContext(section('const LOOP_BASE_MS', '\n\n/* ---------- C4'), context);
  const [key, callback] = [...timers.entries()][0];
  timers.delete(key);
  const running = callback();
  listener(); listener();
  assert.equal(calls, 1);
  assert.equal(timers.size, 0);
  finish();
  await running;
  assert.equal(timers.size, 1);
  context.document.hidden = true;
  const [nextKey, next] = [...timers.entries()][0];
  timers.delete(nextKey);
  await next();
  assert.equal(calls, 1);
  assert.equal(timers.size, 0);
});
