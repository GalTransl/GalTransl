export const MODEL_API_FORMATS = [
  { value: 'openai-chat-completions', label: 'OpenAI Chat Completions' },
  { value: 'openai-responses', label: 'OpenAI Responses' },
  { value: 'anthropic-messages', label: 'Anthropic Messages' },
] as const;

export type ModelApiFormat = typeof MODEL_API_FORMATS[number]['value'];

export const MODEL_PROVIDERS = [
  { id: 'openai', name: 'OpenAI', apiFormat: 'openai-responses', endpoint: 'https://api.openai.com/v1', models: ['gpt-5.4-mini', 'gpt-5.4'] },
  { id: 'anthropic', name: 'Anthropic', apiFormat: 'anthropic-messages', endpoint: 'https://api.anthropic.com/v1', models: ['claude-sonnet-4-6', 'claude-haiku-4-5-20251001'] },
  { id: 'gemini', name: 'Google Gemini', apiFormat: 'openai-chat-completions', endpoint: 'https://generativelanguage.googleapis.com/v1beta/openai', models: ['gemini-2.5-flash', 'gemini-2.5-pro'] },
  { id: 'deepseek', name: 'DeepSeek', apiFormat: 'openai-chat-completions', endpoint: 'https://api.deepseek.com/v1', models: ['deepseek-v4-flash', 'deepseek-v4-pro'] },
  { id: 'moonshot', name: 'Moonshot / Kimi', apiFormat: 'openai-chat-completions', endpoint: 'https://api.moonshot.cn/v1', models: ['kimi-k2.6', 'kimi-k2.5'] },
  { id: 'dashscope', name: 'Alibaba Cloud / Qwen', apiFormat: 'openai-chat-completions', endpoint: 'https://dashscope.aliyuncs.com/compatible-mode/v1', models: ['qwen-plus', 'qwen-flash', 'qwen-max'] },
  { id: 'zhipu', name: 'Zhipu / GLM', apiFormat: 'openai-chat-completions', endpoint: 'https://open.bigmodel.cn/api/paas/v4', models: ['glm-5.3', 'glm-4.7-flash'] },
  { id: 'minimax', name: 'MiniMax', apiFormat: 'anthropic-messages', endpoint: 'https://api.minimaxi.com/anthropic/v1', models: ['MiniMax-M2.7', 'MiniMax-M2.7-highspeed'] },
  { id: 'siliconflow', name: 'SiliconFlow', apiFormat: 'openai-chat-completions', endpoint: 'https://api.siliconflow.cn/v1', models: ['deepseek-ai/DeepSeek-V4-Flash', 'zai-org/GLM-5.3'] },
  { id: 'openrouter', name: 'OpenRouter', apiFormat: 'openai-chat-completions', endpoint: 'https://openrouter.ai/api/v1', models: ['openai/gpt-5.4-mini', 'anthropic/claude-sonnet-4.6'] },
  { id: 'xai', name: 'xAI', apiFormat: 'openai-responses', endpoint: 'https://api.x.ai/v1', models: ['grok-4.3'] },
  { id: 'opencode-go-chat', name: 'OpenCode Go (Chat Completions)', apiFormat: 'openai-chat-completions', endpoint: 'https://opencode.ai/inference/go/openai/v1', models: ['deepseek-v4.1-flash', 'deepseek-v4-pro', 'glm-5.3', 'kimi-k3'] },
  { id: 'opencode-go-responses', name: 'OpenCode Go (Responses)', apiFormat: 'openai-responses', endpoint: 'https://opencode.ai/inference/go/openai/v1', models: ['gpt-5.6-luna', 'gpt-6-luna', 'grok-4.7'] },
  { id: 'opencode-go-messages', name: 'OpenCode Go (Messages)', apiFormat: 'anthropic-messages', endpoint: 'https://opencode.ai/inference/go/anthropic/v1', models: ['minimax-m3', 'claude-haiku-5-5', 'qwen3.8-max'] },
] as const satisfies readonly { id: string; name: string; apiFormat: ModelApiFormat; endpoint: string; models: readonly [string, ...string[]] }[];

type ModelProvider = typeof MODEL_PROVIDERS[number];

export function createModelConnection(provider?: ModelProvider) {
  return { token: '', endpoint: provider?.endpoint ?? '', modelName: provider?.models[0] ?? '',
    apiFormat: provider?.apiFormat ?? MODEL_API_FORMATS[0].value };
}

export function createModelBackend(provider?: ModelProvider) {
  return { tokens: [createModelConnection(provider)], tokenStrategy: 'random', checkAvailable: true,
    globalRequestRPM: 0, apiTimeout: 300, apiErrorWait: 'auto' };
}
