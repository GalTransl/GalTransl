import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement as h } from 'react';
import { act, create } from 'react-test-renderer';
import { createTypeScriptLoader } from './helpers/load-typescript.mjs';

async function fixture(readOnly = false) {
  let status = { connected: false, account: '', login: null };
  const calls = [];
  const opened = [];
  const timers = new Map();
  const load = createTypeScriptLoader({
    setTimeout(callback) { const id = Symbol(); timers.set(id, callback); return id; },
    clearTimeout(id) { timers.delete(id); },
  }, {
    '../lib/api': {
      async fetchCodexAuth() { return status; },
      async updateCodexAuth(action, payload) {
        calls.push([action, JSON.parse(JSON.stringify(payload))]);
        if (action === 'login') status = { connected: false, account: '', login: {
          id: 'pending-login', url: 'https://auth.openai.com/oauth/authorize?state=test', manual: true, error: '',
        } };
        if (action === 'complete') status = { connected: true, account: 'test@example.invalid', login: null };
        if (action === 'cancel' || action === 'logout') status = { connected: false, account: '', login: null };
        return status;
      },
    },
    '../lib/externalLink': { async openExternalUrl(url) { opened.push(url); } },
  });
  const { CodexLogin } = load(new URL('../src/components/CodexLogin.tsx', import.meta.url));
  let renderer;
  await act(async () => { renderer = create(h(CodexLogin, { readOnly })); });
  return {
    calls, opened, timers,
    root: () => renderer.root,
    async click(label) {
      await act(async () => { renderer.root.findAllByType('button').find((node) => node.props.children === label).props.onClick(); });
    },
    async poll(next) {
      status = next;
      const callback = timers.values().next().value;
      assert.ok(callback);
      timers.clear();
      await act(async () => { await callback(); });
    },
    dispose() { act(() => renderer.unmount()); },
  };
}

test('Codex login opens browser authorization and accepts a manual callback without storing tokens in the profile', async () => {
  const f = await fixture();
  try {
    await f.click('登录 OpenAI Codex');
    assert.deepEqual(f.calls, [['login', {}]]);
    assert.equal(f.opened[0], 'https://auth.openai.com/oauth/authorize?state=test');
    assert.equal(f.timers.size, 1);
    const callbackUrl = 'http://localhost:1455/auth/callback?code=code&state=test';
    act(() => f.root().findByType('input').props.onChange({ target: { value: callbackUrl } }));
    await f.click('完成登录');
    assert.deepEqual(f.calls[1], ['complete', { loginId: 'pending-login', callbackUrl }]);
    assert.match(f.root().findByProps({ role: 'status' }).props.children, /test@example.invalid/);
    assert.equal(f.root().findAllByType('input').length, 0);
    assert.equal(f.timers.size, 0);
    await f.click('退出账号');
    assert.equal(f.calls[2][0], 'logout');
  } finally { f.dispose(); }
});

test('Codex callback completion is discovered by polling and unmount clears the timer', async () => {
  const f = await fixture();
  try {
    await f.click('登录 OpenAI Codex');
    await f.poll({ connected: true, account: 'browser-account', login: null });
    assert.match(f.root().findByProps({ role: 'status' }).props.children, /browser-account/);
    await f.click('登录 OpenAI Codex');
    assert.equal(f.timers.size, 1);
  } finally { f.dispose(); }
  assert.equal(f.timers.size, 0);
});

test('Codex pending login can be cancelled and read-only profiles expose no account actions', async () => {
  const f = await fixture();
  try {
    await f.click('登录 OpenAI Codex');
    await f.click('取消登录');
    assert.equal(f.calls[1][0], 'cancel');
    assert.equal(f.root().findAllByType('input').length, 0);
    assert.equal(f.timers.size, 0);
  } finally { f.dispose(); }
  const readOnly = await fixture(true);
  try {
    assert.equal(readOnly.root().findAllByType('button').length, 0);
    assert.deepEqual(readOnly.calls, []);
  } finally { readOnly.dispose(); }
});
