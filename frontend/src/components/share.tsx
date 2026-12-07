"use client";
import { useState, useSyncExternalStore } from "react";
import { catalogueMessages } from "../lib/i18n/catalogue";
import type { Locale } from "../lib/i18n";

export function Share({ url, title, locale }: { url: string; title: string; locale: Locale }) {
  const t = catalogueMessages(locale);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  const interactive = useSyncExternalStore(() => () => {}, () => true, () => false);
  const canShare = useSyncExternalStore(() => () => {}, () => typeof navigator.share === 'function', () => false);
  async function copy() {
    try { await navigator.clipboard.writeText(url); setMessage(t.copied); setFailed(false); }
    catch { setMessage(t.shareFailed); setFailed(true); }
  }
  async function share() {
    try { await navigator.share({ title, url }); }
    catch (error) { if (!(error instanceof DOMException && error.name === 'AbortError')) await copy(); }
  }
  return <div className="share">
    {!interactive && <a href={url}>{t.directLink}</a>}
    {interactive && <button type="button" onClick={copy}>{t.copy}</button>}
    {interactive && canShare && <button type="button" onClick={share}>{t.share}</button>}
    <span role="status">{message}</span>
    {failed && <a href={url}>{url}</a>}
  </div>;
}
