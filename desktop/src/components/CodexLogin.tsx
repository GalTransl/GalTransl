import { useEffect, useState } from 'react';
import { t, useUiLanguage } from '../i18n';
import { message, resolveMessage, type LocalizedText } from '../i18n/core';
import { fetchCodexAuth, updateCodexAuth, type CodexAuthStatus } from '../lib/api';
import { openExternalUrl } from '../lib/externalLink';
import { normalizeError } from '../lib/errors';
import { Button } from './Button';

export function CodexLogin({ readOnly = false }: { readOnly?: boolean }) {
  useUiLanguage();
  const [status, setStatus] = useState<CodexAuthStatus | null>(null);
  const [error, setError] = useState<LocalizedText | null>(null);
  const [callbackUrl, setCallbackUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const login = status?.login;

  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await fetchCodexAuth();
        if (disposed) return;
        setStatus(next);
        if (next.login && !next.login.error) timer = setTimeout(() => void poll(), 1000);
      } catch (err) {
        if (!disposed) setError(normalizeError(err, message('common:codexLogin.failed')));
      }
    };
    void poll();
    return () => { disposed = true; clearTimeout(timer); };
  }, [revision]);

  const perform = async (action: 'login' | 'complete' | 'cancel' | 'logout') => {
    if (readOnly) return;
    setBusy(true);
    setError(null);
    try {
      const next = await updateCodexAuth(action, action === 'complete'
        ? { loginId: status?.login?.id, callbackUrl } : {});
      setStatus(next);
      setCallbackUrl('');
      setRevision((value) => value + 1);
      if (action === 'login' && next.login) await openExternalUrl(next.login.url);
    } catch (err) {
      setError(normalizeError(err, message('common:codexLogin.failed')));
    } finally {
      setBusy(false);
    }
  };

  return <div className="codex-login">
    <p role="status">{status?.connected
      ? t('common:codexLogin.connected', { account: status.account })
      : t('common:codexLogin.disconnected')}</p>
    <span className="field__hint">{t('common:codexLogin.hint')}</span>
    {!readOnly && <div className="codex-login__actions">
      <Button disabled={busy || !!login} onClick={() => void perform('login')}>{t('common:codexLogin.login')}</Button>
      {status?.connected && <Button variant="secondary" disabled={busy} onClick={() => void perform('logout')}>{t('common:codexLogin.logout')}</Button>}
      {login && <Button variant="secondary" disabled={busy} onClick={() => void perform('cancel')}>{t('common:codexLogin.cancel')}</Button>}
    </div>}
    {login && !readOnly && <>
      <p className="field__hint">{t(login.manual ? 'common:codexLogin.manualHint' : 'common:codexLogin.waiting')}</p>
      <a href={login.url} target="_blank" rel="noopener noreferrer"
        onClick={(event) => { event.preventDefault(); void openExternalUrl(login.url); }}>{t('common:codexLogin.openBrowser')}</a>
      <label className="field">
        <span>{t('common:codexLogin.callback')}</span>
        <input value={callbackUrl} onChange={(event) => setCallbackUrl(event.target.value)} autoComplete="off" spellCheck={false}
          placeholder="http://localhost:1455/auth/callback?..." disabled={busy} />
      </label>
      <Button disabled={busy || !callbackUrl.trim()} onClick={() => void perform('complete')}>{t('common:codexLogin.complete')}</Button>
    </>}
    {(error || status?.login?.error) && <p className="field__hint field__hint--error" role="alert">
      {error ? resolveMessage(error) : status?.login?.error}
    </p>}
  </div>;
}
