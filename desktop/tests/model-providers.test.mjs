import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createTypeScriptLoader } from './helpers/load-typescript.mjs';

const load = createTypeScriptLoader();
const { MODEL_PROVIDERS, createModelConnection, findModelProvider, uniqueProfileName } = load(new URL('../src/lib/modelProviders.ts', import.meta.url));
const catalog = (language) => JSON.parse(readFileSync(new URL(`../src/i18n/locales/${language}/common.json`, import.meta.url), 'utf8'));

test('every provider preset has a name in both UI languages', () => {
  const resources = { 'zh-CN': catalog('zh-CN'), en: catalog('en') };
  for (const provider of MODEL_PROVIDERS) {
    const [namespace, path] = provider.nameKey.split(':');
    assert.equal(namespace, 'common', provider.id);
    for (const [language, resource] of Object.entries(resources)) {
      const value = path.split('.').reduce((node, part) => node?.[part], resource);
      assert.ok(typeof value === 'string' && value.trim(), `${provider.id} is missing a ${language} name`);
    }
  }
});

test('presets are identified by endpoint and API format without collisions', () => {
  assert.equal(new Set(MODEL_PROVIDERS.map((provider) => provider.id)).size, MODEL_PROVIDERS.length);
  for (const provider of MODEL_PROVIDERS) {
    assert.equal(findModelProvider(provider.endpoint, provider.apiFormat), provider);
  }
  // OpenCode Go 的 Chat 与 Responses 共用一个地址，只能靠协议区分。
  assert.equal(findModelProvider('https://opencode.ai/inference/go/openai/v1', 'openai-responses').id, 'opencode-go-responses');
  assert.equal(findModelProvider('https://api.openai.com/v1', 'openai-chat-completions'), undefined);
});

test('the direct MiniMax preset offers M4 and preserves the default for new profiles', () => {
  const preset = findModelProvider('https://api.minimaxi.com/anthropic/v1', 'anthropic-messages');
  assert.equal(preset.models[0], 'MiniMax-M2.7');
  assert.ok(preset.models.includes('MiniMax-M4'));
});

test('the bf16.ai preset resolves by endpoint and creates an OpenAI Chat Completions connection', () => {
  const preset = findModelProvider('https://api.bf16.ai/v1', 'openai-chat-completions');
  assert.equal(preset?.id, 'bf16');
  assert.equal(preset.logo, null);
  assert.equal(preset.models[0], 'deepseek/deepseek-v4.1-flash-uncensored');
  assert.deepEqual({ ...createModelConnection(preset) }, {
    token: '',
    endpoint: 'https://api.bf16.ai/v1',
    modelName: 'deepseek/deepseek-v4.1-flash-uncensored',
    apiFormat: 'openai-chat-completions',
  });
});

test('every preset logo has a bundled image', () => {
  const source = readFileSync(new URL('../src/components/ProviderLogo.tsx', import.meta.url), 'utf8');
  const files = [...source.matchAll(/from '\.\.\/assets\/provider-icons\/([^']+)'/g)].map((match) => match[1]);
  for (const file of files) assert.ok(existsSync(new URL(`../src/assets/provider-icons/${file}`, import.meta.url)), file);
  for (const logo of new Set(MODEL_PROVIDERS.map((provider) => provider.logo).filter(Boolean))) {
    assert.match(source, new RegExp(`^  ${logo}: \\{ light: `, 'm'), logo);
  }
});

test('new profiles take the provider name and number duplicates', () => {
  assert.equal(uniqueProfileName('OpenAI', ['DeepSeek']), 'OpenAI');
  assert.equal(uniqueProfileName('新供应商', ['新供应商']), '新供应商 2');
  assert.equal(uniqueProfileName('新供应商', ['新供应商', '新供应商 2', '新供应商 3']), '新供应商 4');
});
