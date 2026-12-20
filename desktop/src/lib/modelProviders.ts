import type { TranslationKey } from '../i18n/core';

export const MODEL_API_FORMATS = [
  { value: 'openai-chat-completions', label: 'OpenAI Chat Completions' },
  { value: 'openai-responses', label: 'OpenAI Responses' },
  { value: 'anthropic-messages', label: 'Anthropic Messages' },
] as const;

export type ModelApiFormat = typeof MODEL_API_FORMATS[number]['value'] | 'openai-codex-responses';

// 地址和协议参考 ZCode 内置供应商模板。Anthropic Messages 的地址写到 /v1 为止：
// 后端只在显式协议的地址后面拼 /messages，不会再补 /v1。
// 编辑器靠 endpoint + apiFormat 认出当前用的是哪个预设，两者组合不能重复。
export const MODEL_PROVIDERS = [
  { id: 'deepseek', nameKey: 'common:modelProviders.deepseek', logo: 'deepseek', apiFormat: 'openai-chat-completions', endpoint: 'https://api.deepseek.com/v1', models: ['deepseek-v4-flash', 'deepseek-v4-pro'] },
  { id: 'opencode-go-chat', nameKey: 'common:modelProviders.opencodeGoChat', logo: 'opencode', apiFormat: 'openai-chat-completions', endpoint: 'https://opencode.ai/inference/go/openai/v1', models: ['deepseek-v4.1-flash', 'deepseek-v4-pro', 'glm-5.3', 'kimi-k3'] },
  { id: 'opencode-go-responses', nameKey: 'common:modelProviders.opencodeGoResponses', logo: 'opencode', apiFormat: 'openai-responses', endpoint: 'https://opencode.ai/inference/go/openai/v1', models: ['gpt-5.6-luna', 'gpt-6-luna', 'grok-4.7'] },
  { id: 'opencode-go-messages', nameKey: 'common:modelProviders.opencodeGoMessages', logo: 'opencode', apiFormat: 'anthropic-messages', endpoint: 'https://opencode.ai/inference/go/anthropic/v1', models: ['minimax-m3', 'claude-haiku-5-5', 'qwen3.8-max'] },
  { id: 'zhipu', nameKey: 'common:modelProviders.zhipu', logo: 'bigmodel', apiFormat: 'openai-chat-completions', endpoint: 'https://open.bigmodel.cn/api/paas/v4', models: ['glm-5.3', 'glm-4.7-flash'] },
  { id: 'zai', nameKey: 'common:modelProviders.zai', logo: 'zai', apiFormat: 'openai-chat-completions', endpoint: 'https://api.z.ai/api/paas/v4', models: ['GLM-5.3', 'GLM-5.3-Flash'] },
  { id: 'bigmodel-coding-plan', nameKey: 'common:modelProviders.bigmodelCodingPlan', logo: 'bigmodel', apiFormat: 'anthropic-messages', endpoint: 'https://open.bigmodel.cn/api/anthropic/v1', models: ['GLM-5.3', 'GLM-5.3-Flash'] },
  { id: 'zai-coding-plan', nameKey: 'common:modelProviders.zaiCodingPlan', logo: 'zai', apiFormat: 'anthropic-messages', endpoint: 'https://api.z.ai/api/anthropic/v1', models: ['GLM-5.3', 'GLM-5.3-Flash'] },
  { id: 'moonshot', nameKey: 'common:modelProviders.moonshot', logo: 'kimi', apiFormat: 'openai-chat-completions', endpoint: 'https://api.moonshot.cn/v1', models: ['kimi-k2.6', 'kimi-k2.5', 'kimi-k3', 'kimi-k3.1-pro'] },
  { id: 'kimi-code-cn', nameKey: 'common:modelProviders.kimiCodeCn', logo: 'kimi', apiFormat: 'openai-chat-completions', endpoint: 'https://api.kimi.com/coding/v1', models: ['k3.1-pro', 'k3.1-pro-highspeed', 'k3'] },
  { id: 'kimi-code-intl', nameKey: 'common:modelProviders.kimiCodeIntl', logo: 'kimi', apiFormat: 'openai-chat-completions', endpoint: 'https://api.kimi.ai/coding/v1', models: ['k3.1-pro', 'k3.1-pro-highspeed', 'k3'] },
  { id: 'minimax', nameKey: 'common:modelProviders.minimax', logo: 'minimax', apiFormat: 'anthropic-messages', endpoint: 'https://api.minimaxi.com/anthropic/v1', models: ['MiniMax-M2.7', 'MiniMax-M2.7-highspeed', 'MiniMax-M3', 'MiniMax-M3.1-Flash', 'MiniMax-M4'] },
  { id: 'minimax-m-plan-cn', nameKey: 'common:modelProviders.minimaxMPlanCn', logo: 'minimax', apiFormat: 'anthropic-messages', endpoint: 'https://api.minimax.cn/anthropic/v1', models: ['MiniMax-M3.1-Flash', 'MiniMax-M3.1-Flash-Preview'] },
  { id: 'dashscope', nameKey: 'common:modelProviders.dashscope', logo: 'alibaba', apiFormat: 'openai-chat-completions', endpoint: 'https://dashscope.aliyuncs.com/compatible-mode/v1', models: ['qwen-plus', 'qwen-flash', 'qwen-max', 'qwen3.8-max', 'qwen3.8-flash'] },
  { id: 'dashscope-intl', nameKey: 'common:modelProviders.dashscopeIntl', logo: 'alibaba', apiFormat: 'openai-chat-completions', endpoint: 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1', models: ['qwen3.8-max', 'qwen3.8-flash', 'qwen3.7-max'] },
  { id: 'dashscope-coding-plan', nameKey: 'common:modelProviders.dashscopeCodingPlan', logo: 'alibaba', apiFormat: 'openai-chat-completions', endpoint: 'https://coding.dashscope.aliyuncs.com/v1', models: ['qwen3.7-plus'] },
  { id: 'dashscope-token-plan-team', nameKey: 'common:modelProviders.dashscopeTokenPlanTeam', logo: 'alibaba', apiFormat: 'openai-chat-completions', endpoint: 'https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1', models: ['qwen3.8-max', 'qwen3.8-flash'] },
  { id: 'xiaomi-mimo', nameKey: 'common:modelProviders.xiaomiMimo', logo: 'mimo', apiFormat: 'anthropic-messages', endpoint: 'https://api.xiaomimimo.com/anthropic/v1', models: ['mimo-v2.6-pro', 'mimo-v2.6-flash', 'mimo-v2.5-pro'] },
  { id: 'xiaomi-mimo-token-plan', nameKey: 'common:modelProviders.xiaomiMimoTokenPlan', logo: 'mimo', apiFormat: 'anthropic-messages', endpoint: 'https://token-plan-cn.xiaomimimo.com/anthropic/v1', models: ['mimo-v2.6-pro', 'mimo-v2.6-flash'] },
  { id: 'tencent-tokenhub-cn', nameKey: 'common:modelProviders.tencentTokenhubCn', logo: 'tencent', apiFormat: 'openai-chat-completions', endpoint: 'https://tokenhub.tencentmaas.com/v1', models: ['hy3', 'hy4-preview'] },
  { id: 'tencent-tokenhub-intl', nameKey: 'common:modelProviders.tencentTokenhubIntl', logo: 'tencent', apiFormat: 'openai-chat-completions', endpoint: 'https://tokenhub-intl.tencentmaas.com/v1', models: ['hy3', 'hy4-preview'] },
  { id: 'volcengine-ark', nameKey: 'common:modelProviders.volcengineArk', logo: 'volcengine', apiFormat: 'anthropic-messages', endpoint: 'https://ark.cn-beijing.volces.com/api/compatible/v1', models: ['doubao-seed-2-1-pro-260915', 'doubao-seed-2-1-lite-260915', 'doubao-seed-2-1-turbo-260628'] },
  { id: 'volcengine-coding-plan', nameKey: 'common:modelProviders.volcengineCodingPlan', logo: 'volcengine', apiFormat: 'anthropic-messages', endpoint: 'https://ark.cn-beijing.volces.com/api/coding/v1', models: ['doubao-seed-2.1-pro', 'doubao-seed-2.1-lite'] },
  { id: 'volcengine-agent-plan', nameKey: 'common:modelProviders.volcengineAgentPlan', logo: 'volcengine', apiFormat: 'anthropic-messages', endpoint: 'https://ark.cn-beijing.volces.com/api/plan/v1', models: ['doubao-seed-2.1-pro', 'doubao-seed-2.1-lite'] },
  { id: 'stepfun', nameKey: 'common:modelProviders.stepfun', logo: 'stepfun', apiFormat: 'anthropic-messages', endpoint: 'https://api.stepfun.com/v1', models: ['step-5-preview', 'step-3.7-flash'] },
  { id: 'stepfun-step-plan', nameKey: 'common:modelProviders.stepfunStepPlan', logo: 'stepfun', apiFormat: 'anthropic-messages', endpoint: 'https://api.stepfun.com/step_plan/v1', models: ['step-5-preview', 'step-3.7-flash'] },
  { id: 'openai', nameKey: 'common:modelProviders.openai', logo: 'openai', apiFormat: 'openai-responses', endpoint: 'https://api.openai.com/v1', models: ['gpt-5.4-mini', 'gpt-5.4'] },
  { id: 'openai-codex', nameKey: 'common:modelProviders.openaiCodex', logo: 'openai', apiFormat: 'openai-codex-responses', endpoint: 'https://chatgpt.com/backend-api/codex', models: ['gpt-6.1-sol', 'gpt-6.1-terra', 'gpt-6-sol', 'gpt-6-luna', 'gpt-5.6-sol'] },
  { id: 'anthropic', nameKey: 'common:modelProviders.anthropic', logo: 'anthropic', apiFormat: 'anthropic-messages', endpoint: 'https://api.anthropic.com/v1', models: ['claude-sonnet-4-6', 'claude-haiku-4-5-20251001', 'claude-sonnet-5-5', 'claude-haiku-5-5'] },
  { id: 'xai', nameKey: 'common:modelProviders.xai', logo: 'xai', apiFormat: 'openai-responses', endpoint: 'https://api.x.ai/v1', models: ['grok-4.3', 'grok-4.7'] },
  { id: 'gemini', nameKey: 'common:modelProviders.gemini', logo: null, apiFormat: 'openai-chat-completions', endpoint: 'https://generativelanguage.googleapis.com/v1beta/openai', models: ['gemini-2.5-flash', 'gemini-2.5-pro'] },
  { id: 'siliconflow', nameKey: 'common:modelProviders.siliconflow', logo: 'siliconflow', apiFormat: 'openai-chat-completions', endpoint: 'https://api.siliconflow.cn/v1', models: ['deepseek-ai/DeepSeek-V4-Flash', 'zai-org/GLM-5.3'] },
  { id: 'openrouter', nameKey: 'common:modelProviders.openrouter', logo: 'openrouter', apiFormat: 'openai-chat-completions', endpoint: 'https://openrouter.ai/api/v1', models: ['openai/gpt-5.4-mini', 'anthropic/claude-sonnet-4.6'] },
  { id: 'bf16', nameKey: 'common:modelProviders.bf16', logo: null, apiFormat: 'openai-chat-completions', endpoint: 'https://api.bf16.ai/v1', models: ['deepseek/deepseek-v4.1-flash-uncensored', 'deepseek/deepseek-v4.1-flash-uncensored-fast', 'qwen/qwen4-35b-a3b-uncensored', 'zai-org/glm-5.3-flash-uncensored', 'zai-org/glm-5.3-uncensored', 'moonshotai/kimi-k3.1-pro-uncensored'] },
] as const satisfies readonly {
  id: string; nameKey: TranslationKey; logo: string | null; apiFormat: ModelApiFormat; endpoint: string;
  models: readonly [string, ...string[]];
}[];

export type ModelProvider = typeof MODEL_PROVIDERS[number];
export type ModelProviderLogo = NonNullable<ModelProvider['logo']>;

export function findModelProvider(endpoint: unknown, apiFormat: unknown) {
  return MODEL_PROVIDERS.find((provider) => provider.endpoint === endpoint && provider.apiFormat === apiFormat);
}

export function createModelConnection(provider?: ModelProvider) {
  return { token: '', endpoint: provider?.endpoint ?? '', modelName: provider?.models[0] ?? '',
    apiFormat: provider?.apiFormat ?? MODEL_API_FORMATS[0].value };
}

export function createModelBackend(provider?: ModelProvider) {
  return { tokens: [createModelConnection(provider)], tokenStrategy: 'random', checkAvailable: true,
    globalRequestRPM: 0, apiTimeout: 300, apiErrorWait: 'auto' };
}

/** 新建配置时的默认名：已被占用就像「新供应商 2」那样往后编号。 */
export function uniqueProfileName(base: string, existing: readonly string[]) {
  const taken = new Set(existing);
  if (!taken.has(base)) return base;
  for (let index = 2; ; index += 1) {
    const name = `${base} ${index}`;
    if (!taken.has(name)) return name;
  }
}
