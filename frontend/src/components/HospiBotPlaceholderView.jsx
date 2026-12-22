import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { renderSafeLines } from './HospiBotWidget';
import { BrandMark, IconAlert, IconBook, IconCheckCircle, IconMessageCircle, IconSend, IconShield } from './Icons';

export default function HospiBotPlaceholderView() {
  const [status, setStatus] = useState(null);
  const [docs, setDocs] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);

  const [docTitle, setDocTitle] = useState('');
  const [docCategory, setDocCategory] = useState('hospital_sop');
  const [docContent, setDocContent] = useState('');
  const [savingDoc, setSavingDoc] = useState(false);

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function loadAll() {
    setError('');
    try {
      const [s, k] = await Promise.all([
        api.getHospiBotStatus(),
        api.getHospiBotKnowledge(),
      ]);
      setStatus(s);
      setDocs(k.documents || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleSend(textOverride = null) {
    const text = (textOverride !== null ? textOverride : input).trim();
    if (!text || sending) return;
    setError('');
    if (textOverride === null) setInput('');
    setSending(true);
    try {
      const res = await api.sendHospiBotMessage(text, conversationId);
      setConversationId(res.conversation_id);
      setMessages((prev) => [...prev, res.user_message, res.assistant_message]);
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  }

  async function handleAddDoc(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    setSavingDoc(true);
    try {
      await api.addHospiBotKnowledge({
        title: docTitle,
        category: docCategory,
        content: docContent,
      });
      setDocTitle('');
      setDocContent('');
      setNotice('Document chunked, embedded, and added to your authorized knowledge base.');
      loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setSavingDoc(false);
    }
  }

  async function handleDeleteDoc(id) {
    if (!window.confirm('Remove this knowledge-base document?')) return;
    setError('');
    try {
      await api.deleteHospiBotKnowledge(id);
      setNotice('Document removed.');
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  const suggestions = status?.suggested_questions || [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
          <BrandMark size={38} alt="HospiBot mark" />
          <div>
            <h2>HospiBot</h2>
            <p>HospiVexa operational assistant grounded in authorized metrics and documentation.</p>
          </div>
        </div>
        <span className={`badge ${status?.provider_status?.available ? 'badge-sage' : 'badge-ochre'}`}>
          {status?.provider_status?.label || 'Loading…'}
        </span>
      </div>

      <div className="alert alert-info">
        <IconShield size={16} />
        <div>
          <strong>Operational &amp; Clinical Safety Boundary:</strong> HospiBot is strictly read-only.
          It cannot launch campaigns, delete records, change settings, or provide medical diagnosis/treatment advice.
        </div>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="hospibot-layout">
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <IconMessageCircle size={16} />
                Assistant Chat
              </h3>
              <p className="card-desc">Responses cite retrieved docs or live server-scoped analytics.</p>
            </div>
            {conversationId && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={async () => {
                  await api.deleteHospiBotConversation(conversationId).catch(() => {});
                  setConversationId(null);
                  setMessages([]);
                }}
              >
                Clear Chat
              </button>
            )}
          </div>

          <div className="hospibot-transcript" style={{ minHeight: 280, maxHeight: 420, overflowY: 'auto' }}>
            {messages.length === 0 ? (
              <div className="chat-entry assistant">
                <div className="chat-meta">HospiBot · Operational Assistant</div>
                Ask about your subscribed patient count, best-performing campaign, failing messages,
                WhatsApp connection checks, templates, or onboarding.
              </div>
            ) : (
              messages.map((m) => (
                <div key={m.id} className={`chat-entry ${m.role === 'user' ? 'admin' : 'assistant'}`}>
                  <div className="chat-meta">
                    {m.role === 'user' ? 'You' : `HospiBot · ${m.provider_used || 'local_rag'}`}
                  </div>
                  {renderSafeLines(m.content)}
                  {m.role === 'assistant' && Array.isArray(m.sources) && m.sources.length > 0 && (
                    <div style={{ marginTop: 6, fontSize: 11, color: '#5F645F' }}>
                      <strong>Sources:</strong> {m.sources.map((s) => s.title).join(' · ')}
                    </div>
                  )}
                </div>
              ))
            )}
            {sending && (
              <div className="chat-entry assistant">
                <div className="chat-meta">HospiBot</div>
                Retrieving authorized context…
              </div>
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            style={{ marginTop: 14, display: 'flex', gap: 8 }}
          >
            <input
              className="input"
              maxLength={1500}
              placeholder="Ask HospiBot an operational question…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={sending}
            />
            <button type="submit" className="btn btn-primary" disabled={sending || !input.trim()}>
              <IconSend size={14} />
              Send
            </button>
          </form>
        </section>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="card">
            <div className="card-header" style={{ marginBottom: 10 }}>
              <h3 className="card-title">Suggested Questions</h3>
            </div>
            <div className="prompt-list">
              {suggestions.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="prompt-chip"
                  onClick={() => handleSend(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>

          <div className="card">
            <div className="card-header" style={{ marginBottom: 10 }}>
              <h3 className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                <IconBook size={15} />
                Knowledge Base ({docs.length})
              </h3>
            </div>
            <div style={{ maxHeight: 220, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 6 }}>
              {docs.map((d) => (
                <div key={d.id} className="dept-row" style={{ fontSize: 12 }}>
                  <div>
                    <strong>{d.title}</strong>
                    <div className="muted" style={{ fontSize: 11 }}>
                      {d.category} · {d.hospital_id ? 'Hospital SOP' : 'Platform Doc'}
                    </div>
                  </div>
                  {status?.can_manage_knowledge && !d.is_system && (
                    <button type="button" className="btn btn-danger btn-sm" style={{ padding: '2px 7px', fontSize: 11 }} onClick={() => handleDeleteDoc(d.id)}>
                      Delete
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>

          {status?.can_manage_knowledge && (
            <div className="card">
              <div className="card-header" style={{ marginBottom: 10 }}>
                <h3 className="card-title">Add Knowledge Document</h3>
              </div>
              <form onSubmit={handleAddDoc} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <input className="input" required placeholder="Document title" value={docTitle} onChange={(e) => setDocTitle(e.target.value)} />
                <select className="select" value={docCategory} onChange={(e) => setDocCategory(e.target.value)}>
                  <option value="hospital_sop">Hospital SOP</option>
                  <option value="guide">User Guide</option>
                  <option value="faq">FAQ</option>
                  <option value="troubleshooting">Troubleshooting</option>
                  <option value="policy">Policy</option>
                </select>
                <textarea className="textarea" required rows={4} placeholder="Approved operational content (never paste passwords or tokens)…" value={docContent} onChange={(e) => setDocContent(e.target.value)} />
                <button type="submit" className="btn btn-primary btn-sm" disabled={savingDoc}>
                  {savingDoc ? 'Indexing…' : 'Index Document'}
                </button>
              </form>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
