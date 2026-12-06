// Driven by python -m unittest qa.test_mobile_consent. No UI, mock HTTP or live accounts.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');
const ts = require('../mobile/node_modules/typescript');

async function main() {
  const source = readFileSync(require.resolve('../mobile/src/agentApi.ts'), 'utf8');
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 },
  });
  const client = await import('data:text/javascript;base64,' + Buffer.from(outputText).toString('base64'));
  const users = JSON.parse(readFileSync(0, 'utf8'));
  const [a, b] = users;
  const login = user => client.setAccountCredential(user.token);
  const cards = () => client.request('/me/opportunities');
  const discover = () => execFileSync(process.env.QA_PYTHON, ['-m', 'privacy_consent', '--db', process.env.QA_DB, 'discover'], { encoding: 'utf8' }).trim();
  const sameText = text => text.replace(/。$/, '');
  const status = code => error => error instanceof client.AgentHttpError && error.status === code;

  for (const user of users) {
    login(user);
    assert.equal((await client.request('/me')).id, user.id);
    assert.equal((await client.api('/profile')).version, 0);
    const draft = await client.api('/reports/preview', { version: 0, text: user.report, read_allowed: true, use_model: false });
    user.profile = await client.api('/commit', { draft_id: draft.draft_id, selected: draft.changes.map(c => c.item_id) });
    assert.ok(user.profile.items.every(i => !i.match_allowed));
    for (const review of user.reviews) {
      review.id = user.profile.items.find(i => sameText(i.text) === sameText(review.text)).id;
      user.profile = await client.reviewItem(review.id, user.profile.version, { confirmed: true, match_allowed: true, binding: review.binding });
    }
    assert.deepEqual(await client.listPreviewGrants(), []);
  }
  assert.equal(discover(), 'created=0');
  const fact = a.reviews[0];
  login(a);
  const old = await client.readPreviewProposal(fact.id);
  assert.deepEqual(await client.listPreviewGrants(), []);
  a.profile = await client.reviewItem(fact.id, a.profile.version, { confirmed: true, match_allowed: false });
  await assert.rejects(client.readPreviewProposal(fact.id), status(404));
  a.profile = await client.reviewItem(fact.id, a.profile.version, { confirmed: true, match_allowed: true, binding: fact.binding });
  await assert.rejects(client.approvePreview(old), status(409));
  await assert.rejects(client.reviewItem(fact.id, a.profile.version - 1, { confirmed: false, match_allowed: false }), status(409));
  for (const user of users) {
    login(user);
    user.grants = [];
    for (const review of user.reviews.filter(r => r.binding.role)) {
      const proposal = await client.readPreviewProposal(review.id);
      assert.equal(proposal.wording.audience, 'recommended_peer');
      assert.equal(proposal.wording.purpose, 'recommendation');
      const grant = await client.approvePreview(proposal);
      assert.equal((await client.approvePreview(proposal)).id, grant.id);
      user.grants.push(grant.id);
    }
    assert.deepEqual((await client.listPreviewGrants()).map(g => g.id).sort(), [...user.grants].sort());
  }
  login(b);
  await assert.rejects(client.approvePreview(old), /当前服务账号/);
  await assert.rejects(client.readPreviewProposal(fact.id), status(404));
  await assert.rejects(client.request('/me/grants/' + a.grants[0], undefined, 'DELETE'), status(404));
  assert.equal(discover(), 'created=1');
  login(a);
  const [left] = await cards();
  const path = '/me/opportunities/' + left.id;
  assert.equal(left.state, 'Pending');
  assert.equal(left.explanation.scene, 'collaboration');
  const pending = await client.request(path + '/decision', { action: 'accept' });
  assert.equal(pending.state, 'Accepted by ' + left.your_side);
  assert.ok(!('introduction' in pending));
  login(b);
  const [right] = await cards();
  assert.equal(right.id, left.id);
  assert.equal(right.state, pending.state);
  assert.ok(!('introduction' in right) && !JSON.stringify(right).includes(fact.id));
  assert.ok(!JSON.stringify(right).includes(sameText(fact.text)));
  const mutual = await client.request(path + '/decision', { action: 'accept' });
  assert.equal(mutual.state, 'Mutual Accepted');
  assert.deepEqual(mutual.introduction, {}); // Neither owner authorized contact fields.

  login(a);
  const grant = (await client.listPreviewGrants()).find(g => g.itemId === fact.id);
  assert.ok(grant);
  await client.revokePreview(grant);
  assert.ok(!(await client.listPreviewGrants()).some(g => g.id === grant.id));
  for (const user of users) {
    login(user);
    const closed = await client.request(path);
    assert.equal(closed.state, 'Revoked');
    assert.deepEqual(Object.keys(closed).sort(), ['id', 'state', 'your_side']);
  }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
