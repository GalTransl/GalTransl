import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement as h } from 'react';
import { act, create } from 'react-test-renderer';
import { createTypeScriptLoader } from './helpers/load-typescript.mjs';

function fixture(readOnly = false, initialConfig = { tokens: [{ token: 'sk-test', modelName: 'custom-alias', endpoint: '' }] }) {
  const load = createTypeScriptLoader();
  const { BackendConfigEditor } = load(new URL('../src/components/BackendConfigEditor.tsx', import.meta.url));
  const { CustomSelect } = load(new URL('../src/components/CustomSelect.tsx', import.meta.url));
  let config = { 'OpenAI-Compatible': initialConfig };
  let renderer;
  function render() {
    renderer.update(h(BackendConfigEditor, { config, onChange, readOnly }));
  }
  function onChange(next) { config = next; render(); }
  act(() => { renderer = create(h(BackendConfigEditor, { config, onChange, readOnly })); });
  const select = (label, currentValue) => renderer.root.findAllByType(CustomSelect).find((node) =>
    node.parent.props.children[0].props.children === label && (currentValue === undefined || node.props.value === currentValue));
  return {
    value: () => JSON.parse(JSON.stringify(config['OpenAI-Compatible'])),
    select,
    change(label, value, currentValue) { act(() => select(label, currentValue).props.onChange({ target: { value } })); },
    addToken() {
      const button = renderer.root.findByProps({ className: 'token-list__add-btn' });
      act(() => button.props.onClick());
    },
    dispose() { act(() => renderer.unmount()); },
  };
}

test('reasoning effort can return to provider defaults or inheritance', () => {
  const f = fixture();
  try {
    for (const label of ['思考开关', '思考类型', '思考开关（全局）', '思考类型（全局）']) {
      assert.equal(f.select(label), undefined);
    }
    assert.equal(f.select('思考等级（全局）').props.value, '');
    assert.equal(f.select('思考等级').props.value, '');
    f.change('思考等级（全局）', 'high');
    assert.equal(f.value().reasoningEffort, 'high');

    f.change('思考等级', 'none');
    assert.equal(f.value().tokens[0].reasoningEffort, 'none');
    assert.equal(f.value().reasoningEffort, 'high');
    assert.equal(f.value().tokens[0].modelName, 'custom-alias');

    for (const label of ['思考等级', '思考等级（全局）']) {
      f.change(label, '');
    }
    assert.equal(Object.hasOwn(f.value(), 'reasoningEffort'), false);
    assert.equal(Object.hasOwn(f.value().tokens[0], 'reasoningEffort'), false);
  } finally { f.dispose(); }
});

test('read-only profiles disable all reasoning controls and ignore edits', () => {
  const f = fixture(true);
  try {
    for (const label of ['思考等级', '思考等级（全局）']) {
      assert.equal(f.select(label).props.disabled, true);
      f.change(label, 'high');
    }
    assert.deepEqual(f.value(), { tokens: [{ token: 'sk-test', modelName: 'custom-alias', endpoint: '' }] });
  } finally { f.dispose(); }
});

test('protocol pills select the API format on the existing token', () => {
  const token = { token: 'sk-test', modelName: 'custom-alias', endpoint: 'https://example.com/v1' };
  const f = fixture(false, { tokens: [token] });
  try {
    const radios = () => f.select('接口协议').findByProps({ role: 'radiogroup' }).findAllByProps({ role: 'radio' });
    assert.deepEqual(radios().map((radio) => [radio.props.children, radio.props['aria-checked']]), [
      ['OpenAI Chat Completions', true],
      ['OpenAI Responses', false],
      ['Anthropic Messages', false],
    ]);
    act(() => radios()[1].props.onClick());
    assert.equal(radios()[1].props['aria-checked'], true);
    assert.deepEqual(f.value().tokens, [{ ...token, apiFormat: 'openai-responses' }]);
  } finally { f.dispose(); }
});

test('switching providers replaces the last connection and clears the old key', () => {
  const previous = { token: 'legacy-key', modelName: 'legacy-model' };
  const f = fixture(false, { tokens: [previous] });
  try {
    assert.equal(f.select('接口协议').props.value, 'openai-chat-completions');
    f.change('导入供应商预设', 'openai');
    assert.deepEqual(f.value().tokens, [{
      token: '', modelName: 'gpt-5.4-mini', endpoint: 'https://api.openai.com/v1', apiFormat: 'openai-responses',
    }]);
    assert.equal(f.select('导入供应商预设').props.value, 'openai');
    f.change('导入供应商预设', 'anthropic');
    assert.equal(f.value().tokens.length, 1);
    assert.equal(f.value().tokens[0].apiFormat, 'anthropic-messages');
  } finally { f.dispose(); }
});

test('only clicking Add token creates a second connection for provider selection', () => {
  const previous = { token: 'legacy-key', modelName: 'legacy-model' };
  const f = fixture(false, { tokens: [previous] });
  try {
    f.addToken();
    assert.equal(f.value().tokens.length, 2);
    f.change('导入供应商预设', 'openai');
    f.change('导入供应商预设', 'anthropic');
    assert.deepEqual(f.value().tokens, [previous, {
      token: '', endpoint: 'https://api.anthropic.com/v1', modelName: 'claude-sonnet-4-6', apiFormat: 'anthropic-messages',
    }]);
  } finally { f.dispose(); }
});

test('provider import fills an empty connection without adding an unused token', () => {
  const f = fixture(false, { tokens: [{ token: '', endpoint: '', modelName: '', contextWindow: 48000 }] });
  try {
    f.change('导入供应商预设', 'anthropic');
    assert.deepEqual(f.value().tokens, [{
      token: '', endpoint: 'https://api.anthropic.com/v1', modelName: 'claude-sonnet-4-6',
      apiFormat: 'anthropic-messages', contextWindow: 48000,
    }]);
  } finally { f.dispose(); }
});

test('a preset can populate the first token in an empty list', () => {
  const f = fixture(false, { tokens: [] });
  try {
    f.change('导入供应商预设', 'openai');
    assert.equal(f.value().tokens.length, 1);
    assert.equal(f.value().tokens[0].apiFormat, 'openai-responses');
  } finally { f.dispose(); }
});

test('OpenCode Go presets select the API format and model without adding tokens', () => {
  const f = fixture();
  try {
    for (const [provider, apiFormat, modelName, path] of [
      ['opencode-go-chat', 'openai-chat-completions', 'deepseek-v4.1-flash', 'openai'],
      ['opencode-go-responses', 'openai-responses', 'gpt-5.6-luna', 'openai'],
      ['opencode-go-messages', 'anthropic-messages', 'minimax-m3', 'anthropic'],
    ]) {
      f.change('导入供应商预设', provider);
      assert.equal(f.select('导入供应商预设').props.value, provider);
      assert.deepEqual(f.value().tokens, [{
        token: '', endpoint: `https://opencode.ai/inference/go/${path}/v1`, apiFormat, modelName,
      }]);
    }
  } finally { f.dispose(); }
});
