// Exercise the shipped offline state machine. No native renderer or server.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { registerHooks } = require('node:module');
const { fileURLToPath } = require('node:url');
const ts = require('../mobile/node_modules/typescript');

registerHooks({
  load(url, context, nextLoad) {
    if (!url.endsWith('/mobile/src/model.ts')) return nextLoad(url, context);
    const source = readFileSync(fileURLToPath(url), 'utf8');
    const compiled = ts.transpileModule(source, {
      compilerOptions: { module: ts.ModuleKind.CommonJS, esModuleInterop: true },
    });
    return { format: 'commonjs', source: compiled.outputText, shortCircuit: true };
  },
});
const model = require('../mobile/src/model.ts');

test('离线样例的意愿修正、双向接受及字段撤销', () => {
  let state = model.initial();
  const grants = { match: true, preview: true, alias: false, address: true };
  for (const id of ['A', 'B']) {
    state = model.importReport({ ...state, active: id }, 'sample', model.demo.profiles[id].report, grants);
    assert.deepEqual(state.people[id].lines, model.demo.profiles[id].lines);
  }
  assert.equal(model.phase(state), 'quiet');
  state = { ...state, active: 'A' };
  const before = state.people.A;
  state = model.revise(state, 2, model.demo.comment);
  assert.ok(state.people.A.version > before.version);
  assert.deepEqual(state.people.A.lines.slice(0, 2), before.lines.slice(0, 2));
  assert.equal(state.people.A.lines[2], model.demo.opened);
  assert.equal(model.phase(state), 'offered');
  state = model.respond(state, 'accepted');
  assert.equal(model.phase(state), 'offered');
  assert.deepEqual(model.disclosure(state, 'B'), []);
  state = model.respond({ ...state, active: 'B' }, 'accepted');
  assert.equal(model.phase(state), 'connected');
  assert.deepEqual(model.disclosure(state, 'A'), [model.contact('A')]);
  assert.deepEqual(model.disclosure(state, 'B'), [model.contact('B')]);
  state = model.setGrant(state, 'address', false);
  assert.deepEqual(model.disclosure(state, 'B'), []);
});
