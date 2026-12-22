import { useEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import {
  BrandMark,
  IconAlert,
  IconMessageCircle,
  IconSend,
} from './Icons';

export function renderSafeLines(text) {
  return String(text || '')
    .split('\n')
    .map((line, idx) => (
      <div key={idx} style={{ minHeight: line.trim() ? undefined : 6 }}>
        {line.replace(/\*\*(.*?)\*\*/g, '$1')}
      </div>
    ));
}

export default function HospiBotWidget() {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [lastFailedMessage, setLastFailedMessage] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const bottomRef = useRef(null);

  async function bootstrap() {
    try {
      const [s, c] = await Promise.all([
        api.getHospiBotStatus(),
        api.getHospiBotConversations(),
      ]);
      setStatus(s);
      setConversations(c.conversations || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    if (open) {
      bootstrap();
    }
  }, [open]);

  useEffect(() => {
    if (open && bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, sending, open]);

  async function openConversation(id) {
    setError('');
    try {
      const detail = await api.getHospiBotConversation(id);
      setConversationId(id);
      setMessages(detail.messages || []);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSend(textOverride = null) {
    const text = (textOverride !== null ? textOverride : input).trim();
    if (!text || sending) return;
    setError('');
    setLastFailedMessage('');
    if (textOverride === null) setInput('');
    setSending(true);
    const tempId = `tmp-${Date.now()}`;
    setMessages((prev) => [...prev, { id: tempId, role: 'user', content: text, sources: [] }]);
    try {
      const res = await api.sendHospiBotMessage(text, conversationId);
      setConversationId(res.conversation_id);
      setMessages((prev) => [
        ...prev.filter((m) => m.id !== tempId),
        { ...res.user_message, created_at: new Date().toISOString() },
        { ...res.assistant_message, created_at: new Date().toISOString() },
      ]);
      if (res.provider_status) {
        setStatus((prev) => ({ ...(prev || {}), provider_status: res.provider_status }));
      }
      const c = await api.getHospiBotConversations();
      setConversations(c.conversations || []);
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== tempId));
      setLastFailedMessage(text);
      setError(err.message);
    } finally {
      setSending(false);
    }
  }

  async function handleClearCurrent() {
    if (conversationId) {
      try {
        await api.deleteHospiBotConversation(conversationId);
        setConversations((prev) => prev.filter((c) => c.id !== conversationId));
      } catch (err) {
        setError(err.message);
        return;
      }
    }
    setConversationId(null);
    setMessages([]);
    setError('');
  }

  const suggestions = status?.suggested_questions || [];

  return (
    <div style={{ position: 'fixed', right: 20, bottom: 20, zIndex: 1100 }}>
      {open ? (
        <div
          role="dialog"
          aria-label="HospiBot operational assistant"
          style={{
            width: 'min(390px, calc(100vw - 32px))',
            height: 'min(540px, calc(100vh - 96px))',
            background: '#F7F6F2',
            border: '1px solid #D6D1C6',
            borderRadius: 10,
            boxShadow: '0 10px 28px rgba(41, 45, 42, 0.14)',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              background: '#292D2A',
              color: '#F7F6F2',
              padding: '11px 14px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
              <BrandMark size={30} alt="HospiBot mark" />
              <div>
                <div style={{ fontWeight: 700, fontSize: 14, lineHeight: 1.2 }}>HospiBot</div>
                <div style={{ fontSize: 11, color: '#C9C5BB' }}>
                  HospiVexa · {status?.provider_status?.label || 'Operational assistant'}
                </div>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                type="button"
                onClick={() => {
                  setConversationId(null);
                  setMessages([]);
                  setError('');
                }}
                style={{ background: 'transparent', border: '1px solid #595E5A', color: '#F7F6F2', borderRadius: 5, fontSize: 11, padding: '3px 7px', cursor: 'pointer' }}
              >
                New
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                style={{ background: 'transparent', border: 'none', color: '#F7F6F2', fontSize: 16, cursor: 'pointer', padding: '0 4px' }}
                aria-label="Close HospiBot"
              >
                ×
              </button>
            </div>
          </div>

          {conversations.length > 0 && (
            <div style={{ background: '#F0EEE8', borderBottom: '1px solid #DDD8CE', padding: '6px 10px', display: 'flex', gap: 6, alignItems: 'center' }}>
              <select
                className="select"
                style={{ fontSize: 11.5, padding: '4px 6px', height: 28 }}
                value={conversationId || ''}
                onChange={(e) => {
                  const val = e.target.value;
                  if (val) openConversation(Number(val));
                  else {
                    setConversationId(null);
                    setMessages([]);
                  }
                }}
              >
                <option value="">History ({conversations.length})</option>
                {conversations.map((c) => (
                  <option key={c.id} value={c.id}>{c.title}</option>
                ))}
              </select>
              {conversationId && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  style={{ fontSize: 11, padding: '3px 8px' }}
                  onClick={handleClearCurrent}
                >
                  Delete
                </button>
              )}
            </div>
          )}

          <div style={{ flex: 1, overflowY: 'auto', padding: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
            {messages.length === 0 && (
              <div style={{ background: '#F0EEE8', border: '1px solid #DDD8CE', borderRadius: 8, padding: 11, fontSize: 12.5, color: '#292D2A', lineHeight: 1.5 }}>
                <strong>Hello! I am HospiBot.</strong> I answer HospiVexa operational questions using
                your authorized live metrics and documentation. I am read-only and do not give medical advice.
                {suggestions.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 10 }}>
                    {suggestions.slice(0, 4).map((q) => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => handleSend(q)}
                        style={{
                          textAlign: 'left',
                          background: '#FFFFFF',
                          border: '1px solid #D6D1C6',
                          color: '#292D2A',
                          borderRadius: 6,
                          padding: '6px 9px',
                          fontSize: 12,
                          cursor: 'pointer',
                        }}
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {messages.map((m) => (
              <div
                key={m.id}
                style={{
                  alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
                  maxWidth: '88%',
                  background: m.role === 'user' ? '#3F6A58' : '#FFFFFF',
                  color: m.role === 'user' ? '#F7F6F2' : '#292D2A',
                  border: m.role === 'user' ? 'none' : '1px solid #DDD8CE',
                  borderRadius: 8,
                  padding: '8px 11px',
                  fontSize: 12.5,
                  lineHeight: 1.45,
                }}
              >
                {renderSafeLines(m.content)}
                {m.role === 'assistant' && Array.isArray(m.sources) && m.sources.length > 0 && (
                  <div style={{ marginTop: 7, paddingTop: 6, borderTop: '1px solid #ECEAE3', fontSize: 11, color: '#5F645F' }}>
                    <strong>Sources:</strong>{' '}
                    {m.sources.map((s) => s.title).join(' · ')}
                  </div>
                )}
              </div>
            ))}

            {sending && (
              <div style={{ alignSelf: 'flex-start', background: '#F0EEE8', borderRadius: 8, padding: '7px 11px', fontSize: 12, color: '#5F645F' }}>
                Thinking…
              </div>
            )}

            {error && (
              <div className="alert alert-error" style={{ fontSize: 12, padding: '8px 10px' }}>
                <IconAlert size={14} />
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <span>{error}</span>
                  {lastFailedMessage && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ alignSelf: 'flex-start', fontSize: 11 }}
                      onClick={() => handleSend(lastFailedMessage)}
                    >
                      Retry
                    </button>
                  )}
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            style={{
              padding: 10,
              borderTop: '1px solid #DDD8CE',
              background: '#F0EEE8',
              display: 'flex',
              gap: 6,
            }}
          >
            <input
              className="input"
              style={{ fontSize: 12.5, background: '#FFFFFF' }}
              value={input}
              maxLength={1500}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about campaigns, patients, setup…"
              disabled={sending}
            />
            <button type="submit" className="btn btn-primary btn-sm" disabled={sending || !input.trim()} aria-label="Send message">
              <IconSend size={14} />
            </button>
          </form>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setOpen(true)}
          style={{
            background: '#3F6A58',
            color: '#F7F6F2',
            border: '1px solid #325547',
            borderRadius: 24,
            padding: '10px 16px',
            fontSize: 13,
            fontWeight: 600,
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            cursor: 'pointer',
            boxShadow: '0 4px 12px rgba(41, 45, 42, 0.18)',
          }}
        >
          <IconMessageCircle size={16} />
          Ask HospiBot
        </button>
      )}
    </div>
  );
}
