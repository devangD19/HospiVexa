import { useState } from 'react';
import { IconBook, IconMessageCircle, IconShield } from './Icons';

const SAMPLE_PROMPTS = [
  'What are the OPD visiting hours for Cardiology and Pediatrics?',
  'Draft a polite appointment reminder template for outpatient follow-ups.',
  'Summarize last week’s campaign delivery and opt-out rates.',
  'Which hospital SOP covers patient WhatsApp consent renewal?',
];

export default function HospiBotPlaceholderView() {
  const [selectedPrompt, setSelectedPrompt] = useState('');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>HospiBot</h2>
          <p>Internal administrative assistant grounded in approved hospital documentation.</p>
        </div>
        <span className="badge badge-slate">Scheduled for Phases 4–5</span>
      </div>

      <div className="alert alert-info">
        <IconShield size={16} />
        <div>
          <strong>Clinical Safety Boundary:</strong> HospiBot is an administrative assistant for
          hospital staff only. It will <strong>not</strong> diagnose conditions, recommend
          treatments, or provide independent medical advice.
        </div>
      </div>

      <div className="hospibot-layout">
        <section className="card" aria-label="HospiBot workspace preview">
          <div className="card-header">
            <div>
              <h3 className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <IconMessageCircle size={16} />
                Assistant Workspace (Preview)
              </h3>
              <p className="card-desc">
                Interface preview only — backend RAG and LLM integration are not enabled yet.
              </p>
            </div>
            <span className="badge badge-neutral">Not connected</span>
          </div>

          <div className="hospibot-transcript">
            <div className="chat-entry assistant">
              <div className="chat-meta">HospiBot · Preview</div>
              Once the hospital knowledge base is connected in Phase 4, I will answer operational
              questions with source citations, help draft Meta-compliant communication templates,
              and summarize aggregate campaign metrics for review before anything is sent.
            </div>

            {selectedPrompt && (
              <>
                <div className="chat-entry admin">
                  <div className="chat-meta">Selected Example Prompt</div>
                  {selectedPrompt}
                </div>
                <div className="chat-entry assistant">
                  <div className="chat-meta">Status</div>
                  No response generated because LLM and vector retrieval services are intentionally
                  offline during this phase.
                </div>
              </>
            )}
          </div>

          <div style={{ marginTop: 14, display: 'flex', gap: 8 }}>
            <input
              className="input"
              disabled
              placeholder="Ask HospiBot once Phase 4–5 knowledge base is enabled…"
              value={selectedPrompt}
              readOnly
            />
            <button type="button" className="btn btn-primary" disabled>
              Send
            </button>
          </div>
        </section>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="card">
            <div className="card-header" style={{ marginBottom: 12 }}>
              <h3 className="card-title">Example Admin Queries</h3>
            </div>
            <div className="prompt-list">
              {SAMPLE_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="prompt-chip"
                  onClick={() => setSelectedPrompt(prompt)}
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
                Planned Capabilities
              </h3>
            </div>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.75 }}>
              <li>Source-cited answers from hospital SOPs, timings &amp; FAQs</li>
              <li>Draft-only WhatsApp template generation &amp; localization</li>
              <li>Natural-language audience rule suggestions (previewed first)</li>
              <li>Aggregate delivery &amp; opt-out trend summaries (no raw PII)</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  );
}
