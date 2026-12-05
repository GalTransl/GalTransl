import { t as translate, useUiLanguage } from "../i18n";
import { useCallback, useEffect, useRef, useState } from 'react';
import { CustomSelect } from './CustomSelect';
import { Icon } from './Icon';
import { Switch } from './Switch';
import { CodexLogin } from './CodexLogin';
import { fetchModelList } from '../lib/api';
import { createModelBackend, createModelConnection, findModelProvider, MODEL_API_FORMATS, MODEL_PROVIDERS } from '../lib/modelProviders';
import { message, resolveMessage, type LocalizedText } from '../i18n/core';
import { normalizeError } from '../lib/errors';
import { AnimatedCollapse } from './UiMotion';
import { useStableListKeys } from '../lib/useStableListKeys';

type TokenEntry = {
  token: string;
  endpoint: string;
  modelName: string;
  apiFormat?: string;
  stream?: boolean;
  /** 思考等级的令牌级覆盖；留空跟随 OpenAI-Compatible 全局设置 */
  reasoningEffort?: string;
  /** 模型上下文窗口（token）：数字，或后端能解析的写法（如 "128k"）；留空表示用默认窗口 */
  contextWindow?: number | string;
};

/**
 * 留空时的上下文窗口，与后端 DEFAULT_CONTEXT_WINDOW（GalTransl/Agent/runtime.py）保持一致。
 * 这里只是把"留空等于多少"显示给人看，真正的默认值由后端兜底。
 */
const DEFAULT_CONTEXT_WINDOW = 200000;

const REASONING_EFFORT_OPTIONS = [
  { value: 'none', label: 'common:backendConfigEditor.reasoningEffort_none' },
  { value: 'minimal', label: 'common:backendConfigEditor.reasoningEffort_minimal' },
  { value: 'low', label: 'common:backendConfigEditor.reasoningEffort_low' },
  { value: 'medium', label: 'common:backendConfigEditor.reasoningEffort_medium' },
  { value: 'high', label: 'common:backendConfigEditor.reasoningEffort_high' },
  { value: 'xhigh', label: 'common:backendConfigEditor.reasoningEffort_xhigh' },
  { value: 'max', label: 'common:backendConfigEditor.reasoningEffort_max' },
] as const;

/**
 * 「上下文大小」输入 → 配置值。
 *
 * 纯数字写成 number（配置文件里就是 `contextWindow: 200000`）；`128k` 这类带单位的写法原样交给
 * 后端解析（Agent 侧 _parse_context_window 认 k 后缀）；清空则删掉这个键，让后端用默认窗口。
 */
function parseContextWindowInput(raw: string): number | string | undefined {
  const text = raw.trim();
  if (!text) return undefined;
  return /^\d+$/.test(text) ? Number(text) : text;
}

type BackendConfigEditorProps = {
  config: Record<string, unknown>;
  onChange: (newConfig: Record<string, unknown>) => void;
  readOnly?: boolean;
  /** Optional proxy config (e.g., project-level proxy) to use when fetching the model list. */
  proxy?: { http?: string; https?: string } | null;
};

export function BackendConfigEditor({ config, onChange, readOnly = false, proxy = null }: BackendConfigEditorProps) {
  useUiLanguage();
  const hasOai = 'OpenAI-Compatible' in config;
  const hasSakura = 'SakuraLLM' in config;

  const oaiConfig = (config?.['OpenAI-Compatible'] || {}) as Record<string, unknown>;
  const sakuraConfig = (config?.['SakuraLLM'] || {}) as Record<string, unknown>;

  const tokens = (Array.isArray(oaiConfig.tokens) ? oaiConfig.tokens : []) as TokenEntry[];
  const lastToken = tokens[tokens.length - 1];
  const [codexProvider] = useState(() => tokens.length > 0 && tokens.every((entry) => entry.apiFormat === 'openai-codex-responses')
    ? MODEL_PROVIDERS.find((provider) => provider.id === 'openai-codex') : undefined);
  const selectedProvider = findModelProvider(lastToken?.endpoint, lastToken?.apiFormat);

  const tokenKeys = useStableListKeys(tokens);

  // 哪些令牌是展开的（只记下标，纯视图状态，不写进配置）。
  // 令牌多了整页会拉得很长，所以默认只展开第一张；「添加令牌」时只留新的那张展开。
  const [expandedTokens, setExpandedTokens] = useState<Set<number>>(
    () => new Set(tokens.length > 0 ? [0] : []),
  );

  // 取消勾选后端类型时把整段配置暂存在这里，重新勾选时原样还回去；
  // 删除只有点「保存」后才会真正落盘（取消/关闭弹窗时随组件卸载一起丢弃）。
  const removedSectionsRef = useRef<Record<string, Record<string, unknown>>>({});

  // Toggle backend type presence
  const toggleBackendType = useCallback((type: 'OpenAI-Compatible' | 'SakuraLLM', enabled: boolean) => {
    if (readOnly) return;
    if (enabled) {
      const removed = removedSectionsRef.current[type];
      if (removed) {
        delete removedSectionsRef.current[type];
        onChange({ ...config, [type]: removed });
        return;
      }
      if (type === 'OpenAI-Compatible') {
        onChange({
          ...config,
          'OpenAI-Compatible': {
            ...createModelBackend(),
          },
        });
        // 预置的这条是全新的一张，展开它——否则刚勾上后端类型就只看到一张收起的卡片
        setExpandedTokens(new Set([0]));
      } else {
        onChange({
          ...config,
          SakuraLLM: {
            // 勾选后端类型时自动预置一个端点，相当于替用户点了一次「添加端点」
            endpoints: [''],
            rewriteModelName: '',
          },
        });
      }
    } else {
      const removed = config[type];
      if (removed && typeof removed === 'object') {
        removedSectionsRef.current[type] = removed as Record<string, unknown>;
      }
      const next = { ...config };
      delete next[type];
      onChange(next);
    }
  }, [config, onChange, readOnly]);

  // Update a single key in OpenAI-Compatible section
  const updateOai = useCallback((key: string, value: unknown) => {
    if (readOnly) return;
    onChange({ ...config, 'OpenAI-Compatible': { ...oaiConfig, [key]: value } });
  }, [config, oaiConfig, onChange, readOnly]);

  // Update a single key in SakuraLLM section
  const updateSakura = useCallback((key: string, value: unknown) => {
    if (readOnly) return;
    onChange({ ...config, SakuraLLM: { ...sakuraConfig, [key]: value } });
  }, [config, sakuraConfig, onChange, readOnly]);

  const sakuraEndpoints = (Array.isArray(sakuraConfig.endpoints)
    ? sakuraConfig.endpoints
    : [String(sakuraConfig.endpoints ?? sakuraConfig.endpoint ?? '')]) as string[];

  const updateSakuraEndpoint = useCallback((index: number, val: string) => {
    if (readOnly) return;
    const next = [...sakuraEndpoints];
    next[index] = val;
    updateSakura('endpoints', next);
  }, [sakuraEndpoints, updateSakura, readOnly]);

  const addSakuraEndpoint = useCallback(() => {
    if (readOnly) return;
    const next = [...sakuraEndpoints, ''];
    updateSakura('endpoints', next);
  }, [sakuraEndpoints, updateSakura, readOnly]);

  const removeSakuraEndpoint = useCallback((index: number) => {
    if (readOnly) return;
    const next = sakuraEndpoints.filter((_, i) => i !== index);
    updateSakura('endpoints', next);
  }, [sakuraEndpoints, updateSakura, readOnly]);

  // Per-token model-list fetch state
  type ModelsState = { source: TokenEntry; loading: boolean; error: LocalizedText | null; models: string[] };
  const [modelsState, setModelsState] = useState<Record<string, ModelsState>>({});
  // Which token's model dropdown is currently open (null = none)
  const [openDropdownKey, setOpenDropdownKey] = useState<string | null>(null);
  const dropdownContainerRef = useRef<HTMLDivElement | null>(null);

  // Tokens list operations
  const addToken = () => {
    updateOai('tokens', [...tokens, createModelConnection(codexProvider)]);
    setExpandedTokens(new Set([tokens.length]));
    setOpenDropdownKey(null);
  };

  const applyProvider = (providerId: string) => {
    if (readOnly) return;
    const provider = MODEL_PROVIDERS.find((item) => item.id === providerId);
    if (!provider || provider.apiFormat === 'openai-codex-responses' || codexProvider) return;
    setExpandedTokens(new Set([Math.max(0, tokens.length - 1)]));
    setOpenDropdownKey(null);
    if (!hasOai) {
      delete removedSectionsRef.current['OpenAI-Compatible'];
      onChange({ ...config, 'OpenAI-Compatible': createModelBackend(provider) });
      return;
    }
    const entry = createModelConnection(provider);
    updateOai('tokens', lastToken ? [...tokens.slice(0, -1), {
      ...lastToken,
      ...entry,
      token: lastToken.endpoint === entry.endpoint ? lastToken.token : entry.token,
    }] : [entry]);
  };

  const removeToken = useCallback((index: number) => {
    if (readOnly) return;
    const next = tokens.filter((_, i) => i !== index);
    updateOai('tokens', next);
    // 折叠状态是按下标记的，删掉一条之后后面的下标整体前移，这里跟着挪；
    // 删掉的正好是展开的那张时，让相邻的一张接手展开，免得列表里一张细节都看不到。
    setExpandedTokens((prev) => {
      const adjusted = new Set<number>();
      for (const i of prev) {
        if (i === index) continue;
        adjusted.add(i > index ? i - 1 : i);
      }
      if (prev.has(index) && next.length > 0) adjusted.add(Math.min(index, next.length - 1));
      return adjusted;
    });
    // 模型下拉是按下标打开的，删一条之后下标已经对不上了，直接关掉
    setOpenDropdownKey(null);
  }, [tokens, updateOai, readOnly]);

  const toggleTokenExpanded = useCallback((index: number) => {
    setExpandedTokens((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
    // 收起时输入框会被卸载，留着打开状态的话再展开会莫名其妙弹回一个模型下拉
    setOpenDropdownKey((cur) => (cur === tokenKeys[index] ? null : cur));
  }, [tokenKeys]);

  const updateToken = useCallback((index: number, field: keyof TokenEntry, value: string | number | boolean | undefined) => {
    if (readOnly || (field === 'apiFormat' && (codexProvider || value === 'openai-codex-responses'))) return;
    const next = tokens.map((t, i) => {
      if (i !== index) return t;
      return { ...t, [field]: value };
    });
    updateOai('tokens', next);
  }, [tokens, updateOai, readOnly, codexProvider]);

  // Close dropdown on outside click
  useEffect(() => {
    if (openDropdownKey == null) return;
    const handler = (e: MouseEvent) => {
      if (dropdownContainerRef.current && !dropdownContainerRef.current.contains(e.target as Node)) {
        setOpenDropdownKey(null);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [openDropdownKey]);

  const handleFetchModels = useCallback(async (index: number) => {
    const entry = tokens[index];
    const rowKey = tokenKeys[index];
    setModelsState((prev) => ({
      ...prev,
      [rowKey]: { source: entry, loading: true, error: null, models: [] },
    }));
    try {
      const res = await fetchModelList({
        endpoint: entry.endpoint || '',
        token: entry.token || '',
        apiFormat: entry.apiFormat,
        proxy: proxy && (proxy.http || proxy.https) ? proxy : null,
      });
      setModelsState((prev) => prev[rowKey]?.source !== entry ? prev : {
        ...prev, [rowKey]: { source: entry, loading: false, error: null, models: res.models },
      });
    } catch (err) {
      const msg = normalizeError(err, message("common:backendConfigEditor.msg_message_failed"));
      setModelsState((prev) => prev[rowKey]?.source !== entry ? prev : {
        ...prev, [rowKey]: { source: entry, loading: false, error: msg, models: [] },
      });
    }
  }, [tokens, tokenKeys, proxy]);

  return (
    <>
      {/* Backend type selector */}
      {!codexProvider && <label className="field">
        <span>{translate("common:backendConfigEditor.field_message_backend")}</span>
        <div className="backend-type-toggle">
          <label className="toggle-checkbox">
            <input
              type="checkbox"
              disabled={readOnly}
              checked={hasOai}
              onChange={(e) => toggleBackendType('OpenAI-Compatible', e.target.checked)}
            />
            <span>{translate("common:backendConfigEditor.toggleCheckbox_message_openAI")}</span>
          </label>
          <label className="toggle-checkbox">
            <input
              type="checkbox"
              disabled={readOnly}
              checked={hasSakura}
              onChange={(e) => toggleBackendType('SakuraLLM', e.target.checked)}
            />
            <span>{translate("common:backendConfigEditor.toggleCheckbox_message_sakuraModel")}</span>
          </label>
        </div>
      </label>}

      {!readOnly && !codexProvider && (
        <label className="field field--inline">
          <span>{translate("common:backendConfigEditor.importProvider")}</span>
          <CustomSelect value={selectedProvider?.id ?? ''} onChange={(event) => applyProvider(event.target.value)}
            aria-label={translate("common:backendConfigEditor.importProvider")}>
            <option value="" disabled>{translate("common:backendConfigEditor.selectProvider")}</option>
            {MODEL_PROVIDERS.filter((provider) => provider.apiFormat !== 'openai-codex-responses').map((provider) => <option key={provider.id} value={provider.id}>{translate(provider.nameKey)}</option>)}
          </CustomSelect>
          {lastToken && <span className="field__hint">{translate("common:backendConfigEditor.providerPresetTarget")}</span>}
        </label>
      )}

      {/* OpenAI-Compatible section */}
      {hasOai && (
        <>
          <h3 className="config-section-title">{translate("common:backendConfigEditor.backendConfigEditor_message_openAI")}</h3>

          {/* Tokens list */}
          <div className="token-list">
            <div className="token-list__header">
              <span className="token-list__title">{translate("common:backendConfigEditor.tokenListHeader_message_aPIToken")}</span>
              {!readOnly && (
                <button type="button" className="token-list__add-btn" onClick={addToken}>{translate("common:backendConfigEditor.tokenListHeader_message_addToken")}</button>
              )}
            </div>

            {tokens.length === 0 && (
              <div className="token-list__empty">{translate("common:backendConfigEditor.tokenList_message_emptyTokenAddTokenButtonAdd")}</div>
            )}

            {tokens.map((t, idx) => {
              const rowKey = tokenKeys[idx];
              const lastFetch = modelsState[rowKey];
              const ms = lastFetch && lastFetch.source.endpoint === t.endpoint && lastFetch.source.apiFormat === t.apiFormat && lastFetch.source.token === t.token ? lastFetch : undefined;
              const apiFormat = t.apiFormat ?? MODEL_API_FORMATS[0].value;
              const provider = findModelProvider(t.endpoint, apiFormat);
              const presetModels = provider?.models ?? [];
              const isMiniMaxM4 = provider?.id === 'minimax' && t.modelName === 'MiniMax-M4';
              const cannotDisableThinking = isMiniMaxM4 && (t.reasoningEffort || oaiConfig.reasoningEffort) === 'none';
              const models = [...new Set([...presetModels, ...(ms?.models ?? [])])];
              const open = expandedTokens.has(idx);
              // 收起时头部这行就是这张卡片的全部可见信息：模型名 · 地址 · key 尾号，
              // 足够认出是哪一条；网址去掉协议前缀，不然一行放不下多长的地址。
              const summary = [
                (t.modelName ?? '').trim(),
                t.apiFormat ? MODEL_API_FORMATS.find((format) => format.value === t.apiFormat)?.label : '',
                (t.endpoint ?? '').trim().replace(/^https?:\/\//i, '').replace(/\/+$/, ''),
                (t.token ?? '').trim() ? `…${(t.token ?? '').trim().slice(-4)}` : '',
              ].filter(Boolean).join(' · ');
              return (
              <div key={tokenKeys[idx]} className={`token-entry token-entry--animated${open ? '' : ' token-entry--collapsed'}`}>
                <div className="token-entry__header">
                  <button
                    type="button"
                    className="token-entry__toggle"
                    onClick={() => toggleTokenExpanded(idx)}
                    aria-expanded={open}
                    title={translate("common:backendConfigEditor.tokenEntryToggleBtn_title_collapseOrExpand")}
                  >
                    <Icon name="chevron-right" className="token-entry__chevron" />
                    <span className="token-entry__index">{translate("common:backendConfigEditor.tokenEntryHeader_message_token", { value: idx + 1 })}</span>
                    {!open && (
                      <span className="token-entry__summary">
                        {summary || translate("common:backendConfigEditor.tokenEntrySummary_message_notConfigured")}
                      </span>
                    )}
                  </button>
                  {!readOnly && (
                    <button
                      type="button"
                      className="token-entry__remove-btn"
                      onClick={() => removeToken(idx)}
                      title={translate("common:backendConfigEditor.tokenEntryRemoveBtn_title_deleteToken")}
                    >
                      <Icon name="close" />
                    </button>
                  )}
                </div>
                <AnimatedCollapse open={open} className="token-entry__collapse">
                <div className="token-entry__body">
                {apiFormat !== 'openai-codex-responses' && <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.apiFormat")}</span>
                  <CustomSelect segmented className="token-entry__protocol" value={apiFormat} disabled={readOnly}
                    aria-label={translate("common:backendConfigEditor.apiFormat")}
                    onChange={(event) => updateToken(idx, 'apiFormat', event.target.value)}>
                    {MODEL_API_FORMATS.map((format) => <option key={format.value} value={format.value}>{format.label}</option>)}
                  </CustomSelect>
                </label>}
                {apiFormat === 'openai-codex-responses' ? <CodexLogin readOnly={readOnly} /> : <>
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_aPIKey")}</span>
                  <input
                    type="text"
                    disabled={readOnly}
                    value={t.token ?? ''}
                    onChange={(e) => updateToken(idx, 'token', e.target.value)}
                    placeholder={translate("common:backendConfigEditor.fieldFieldInline_placeholder_sk")}
                  />
                </label>
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_baseURL")}</span>
                  <input
                    type="text"
                    disabled={readOnly}
                    value={t.endpoint ?? ''}
                    onChange={(e) => updateToken(idx, 'endpoint', e.target.value)}
                    placeholder={translate("common:backendConfigEditor.fieldFieldInline_placeholder_http1270018080")}
                  />
                </label>
                </>}
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_modelName")}</span>
                  <div className="model-name-row">
                    <div
                      className={`model-name-combo${openDropdownKey === rowKey ? ' model-name-combo--open' : ''}`}
                      ref={openDropdownKey === rowKey ? dropdownContainerRef : undefined}
                    >
                      <input
                        type="text"
                        disabled={readOnly}
                        value={t.modelName ?? ''}
                        onChange={(e) => updateToken(idx, 'modelName', e.target.value)}
                        placeholder={translate("common:backendConfigEditor.modelNameRow_placeholder_gpt4oMini")}
                        className="model-name-combo__input"
                        onFocus={() => {
                          if (models.length > 0) setOpenDropdownKey(rowKey);
                        }}
                      />
                      {!readOnly && models.length > 0 && (
                        <button
                          type="button"
                          className="model-name-combo__arrow"
                          onClick={() => setOpenDropdownKey((cur) => (cur === rowKey ? null : rowKey))}
                          aria-label={translate("common:backendConfigEditor.modelNameComboArrow_ariaLabel_model")}
                          aria-expanded={openDropdownKey === rowKey}
                        >
                          <svg width="12" height="8" viewBox="0 0 12 8" fill="none" aria-hidden="true">
                            <path d="M1.5 1.5L6 6l4.5-4.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                          </svg>
                        </button>
                      )}
                      {!readOnly && openDropdownKey === rowKey && models.length > 0 && (
                        <div className="custom-select__panel model-name-combo__panel" role="listbox">
                          {models.map((m) => (
                            <button type="button"
                              key={m}
                              role="option"
                              aria-selected={t.modelName === m}
                              className={`custom-select__option${t.modelName === m ? ' custom-select__option--selected' : ''}`}
                              onClick={() => {
                                updateToken(idx, 'modelName', m);
                                setOpenDropdownKey(null);
                              }}
                            >
                              {m}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                    {!readOnly && (
                      <button
                        type="button"
                        className="model-name-row__fetch-btn"
                        onClick={() => {
                          setOpenDropdownKey(rowKey);
                          void handleFetchModels(idx);
                        }}
                        disabled={ms?.loading}
                        title={translate("common:backendConfigEditor.modelNameRowFetchBtn_title_currentAPIKeyBaseURLModel")}
                      >
                        {ms?.loading ? translate("common:backendConfigEditor.modelNameRowFetchBtn_message_text") : translate("common:backendConfigEditor.modelNameRowFetchBtn_message_model")}
                      </button>
                    )}
                  </div>
                  {ms?.error && (
                    <span className="field__hint field__hint--error">{translate("common:backendConfigEditor.fieldFieldInline_message_failed", { error: resolveMessage(ms.error) })}</span>
                  )}
                  {ms && !ms.error && ms.models.length > 0 && (
                    <span className="field__hint">{translate("common:backendConfigEditor.fieldFieldInline_message_doneCountModelSelect", { count: ms.models.length })}</span>
                  )}
                  {ms && !ms.loading && !ms.error && ms.models.length === 0 && (
                    <span className="field__hint">{translate("common:backendConfigEditor.emptyModelList")}</span>
                  )}
                </label>
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_text")}</span>
                  {/* 三态（跟随全局/是/否），开关表达不了「跟随全局」，用三个胶囊 */}
                  <CustomSelect
                    segmented
                    aria-label={translate("common:backendConfigEditor.fieldFieldInline_message_text")}
                    disabled={readOnly}
                    value={t.stream == null ? '' : String(t.stream)}
                    onChange={(e) => {
                      if (e.target.value === '') updateToken(idx, 'stream', undefined);
                      else updateToken(idx, 'stream', e.target.value === 'true');
                    }}
                  >
                    <option value="">{translate("common:backendConfigEditor.fieldFieldInline_message_settings")}</option>
                    <option value="true">{translate("common:backendConfigEditor.fieldFieldInline_message_textVariant2")}</option>
                    <option value="false">{translate("common:backendConfigEditor.fieldFieldInline_message_textVariant3")}</option>
                  </CustomSelect>
                </label>
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_context")}</span>
                  <input
                    type="text"
                    inputMode="numeric"
                    disabled={readOnly}
                    value={t.contextWindow == null ? '' : String(t.contextWindow)}
                    onChange={(e) => updateToken(idx, 'contextWindow', parseContextWindowInput(e.target.value))}
                    placeholder={translate("common:backendConfigEditor.fieldFieldInline_placeholder_default", { DEFAULT_CONTEXT_WINDOW: DEFAULT_CONTEXT_WINDOW })}
                  />
                  <span className="field__hint">{translate("common:backendConfigEditor.fieldFieldInline_message_modelContextTokenAgentContextUsageEmpty", { DEFAULT_CONTEXT_WINDOW: DEFAULT_CONTEXT_WINDOW })}</span>
                </label>
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_reasoningEffort")}</span>
                  <CustomSelect
                    disabled={readOnly}
                    value={String(t.reasoningEffort ?? '')}
                    onChange={(e) => updateToken(idx, 'reasoningEffort', e.target.value || undefined)}
                  >
                    <option value="">{translate("common:backendConfigEditor.fieldFieldInline_message_settings")}</option>
                    {REASONING_EFFORT_OPTIONS.map(({ value, label }) => (
                      <option key={value} value={value} disabled={isMiniMaxM4 && value === 'none'}>{translate(label)}</option>
                    ))}
                  </CustomSelect>
                  {cannotDisableThinking ? (
                    <span className="field__hint field__hint--error">{translate("common:backendConfigEditor.minimaxM4CannotDisableThinking")}</span>
                  ) : (
                    <span className="field__hint">{translate("common:backendConfigEditor.fieldFieldInline_hint_reasoningEffort")}</span>
                  )}
                </label>
                </div>
                </AnimatedCollapse>
              </div>
              );
            })}
          </div>
          <label className="field">
            <span>{translate("common:backendConfigEditor.field_message_token")}</span>
            <CustomSelect
              segmented
              aria-label={translate("common:backendConfigEditor.field_message_token")}
              disabled={readOnly}
              value={String(oaiConfig.tokenStrategy ?? 'random')}
              onChange={(e) => updateOai('tokenStrategy', e.target.value)}
            >
              <option value="random">{translate("common:backendConfigEditor.field_message_text")}</option>
              <option value="fallback">{translate("common:backendConfigEditor.field_message_textVariant2")}</option>
            </CustomSelect>
            <span className="field__hint">{translate("common:backendConfigEditor.field_message_randomFallbackCountCount")}</span>
          </label>
          <label className="field field--switch">
            <span>{translate("common:backendConfigEditor.field_message_textVariant3")}</span>
            <Switch
              checked={oaiConfig.stream !== false}
              disabled={readOnly}
              onChange={(next) => updateOai('stream', next)}
            />
            <span className="field__hint">
              {translate("common:backendConfigEditor.field_message_defaultSentenceTranslationTextFileProgressTranslationDisable")}
            </span>
          </label>
          <hr className="backend-config-divider" />
          <label className="field">
            <span>{translate("common:backendConfigEditor.field_message_reasoningEffort")}</span>
            <CustomSelect
              disabled={readOnly}
              value={String(oaiConfig.reasoningEffort ?? '')}
              onChange={(e) => updateOai('reasoningEffort', e.target.value || undefined)}
            >
              <option value="">{translate("common:backendConfigEditor.providerDefault")}</option>
              {REASONING_EFFORT_OPTIONS.map(({ value, label }) => (
                <option key={value} value={value}>{translate(label)}</option>
              ))}
            </CustomSelect>
            <span className="field__hint">{translate("common:backendConfigEditor.field_hint_reasoningEffort")}</span>
          </label>
          <label className="field field--switch">
            <span>{translate("common:backendConfigEditor.field_message_model")}</span>
            <Switch
              checked={oaiConfig.checkAvailable !== false}
              disabled={readOnly}
              onChange={(next) => updateOai('checkAvailable', next)}
            />
          </label>
          <label className="field">
            <span>{translate("common:backendConfigEditor.field_message_seconds")}</span>
            <input
              disabled={readOnly}
              type="number"
              value={String(oaiConfig.apiTimeout ?? 300)}
              onChange={(e) => updateOai('apiTimeout', Number(e.target.value))}
            />
          </label>
          <label className="field">
            <span>{translate("common:backendConfigEditor.field_message_rPM")}</span>
            <input
              disabled={readOnly}
              type="number"
              min={0}
              value={String(oaiConfig.globalRequestRPM ?? 0)}
              onChange={(e) => updateOai('globalRequestRPM', Number(e.target.value))}
            />
            <span className="field__hint">{translate("common:backendConfigEditor.field_message_0Job")}</span>
          </label>
          <label className="field">
            <span>{translate("common:backendConfigEditor.field_message_aPIErrorWait")}</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(oaiConfig.apiErrorWait ?? 'auto')}
              onChange={(e) => updateOai('apiErrorWait', e.target.value)}
            />
            <span className="field__hint">{translate("common:backendConfigEditor.field_message_auto0120Seconds")}</span>
          </label>
        </>
      )}

      {/* SakuraLLM section */}
      {hasSakura && (
        <>
          <h3 className="config-section-title" style={{ marginTop: hasOai ? '24px' : undefined }}>{translate("common:backendConfigEditor.backendConfigEditor_message_sakuraModel")}</h3>

          <div className="token-list">
            <div className="token-list__header">
              <span className="token-list__title">{translate("common:backendConfigEditor.tokenListHeader_message_text")}</span>
              {!readOnly && (
                <button type="button" className="token-list__add-btn" onClick={addSakuraEndpoint}>{translate("common:backendConfigEditor.tokenListHeader_message_add")}</button>
              )}
            </div>

            {sakuraEndpoints.length === 0 && (
              <div className="token-list__empty">{translate("common:backendConfigEditor.tokenList_message_emptyAddButtonAdd")}</div>
            )}

            {sakuraEndpoints.map((ep, idx) => (
              <div key={idx} className="token-entry" style={{ marginBottom: '12px' }}>
                <div className="token-entry__header">
                  <span className="token-entry__index">{translate("common:backendConfigEditor.tokenEntryHeader_message_text", { value: idx + 1 })}</span>
                  {!readOnly && (
                    <button
                      type="button"
                      className="token-entry__remove-btn"
                      onClick={() => removeSakuraEndpoint(idx)}
                      title={translate("common:backendConfigEditor.tokenEntryRemoveBtn_title_delete")}
                    >
                      <Icon name="close" />
                    </button>
                  )}
                </div>
                <label className="field field--inline">
                  <span>{translate("common:backendConfigEditor.fieldFieldInline_message_address")}</span>
                  <input
                    type="text"
                    disabled={readOnly}
                    value={ep}
                    onChange={(e) => updateSakuraEndpoint(idx, e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        addSakuraEndpoint();
                      }
                    }}
                    placeholder={translate("common:backendConfigEditor.fieldFieldInline_placeholder_http1270018501")}
                  />
                </label>
              </div>
            ))}
          </div>

          <label className="field" style={{ marginTop: '12px' }}>
            <span>{translate("common:backendConfigEditor.field_message_customModelName")}</span>
            <input
              disabled={readOnly}
              type="text"
              value={String(sakuraConfig.rewriteModelName ?? '')}
              onChange={(e) => updateSakura('rewriteModelName', e.target.value)}
            />
            <span className="field__hint">{translate("common:backendConfigEditor.field_message_ollamaChangeItem")}</span>
          </label>
        </>
      )}
    </>
  );
}
