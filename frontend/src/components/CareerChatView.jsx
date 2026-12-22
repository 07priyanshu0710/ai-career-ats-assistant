import React, { useState, useEffect, useRef } from 'react';
import { resumeApi } from '../api/client';
import { MessageSquare, Send, Bot, User, Loader2 } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

const INITIAL_MESSAGE = {
  sender: 'bot',
  text: 'Hello! I am your Career Advisor. Ask me anything about your uploaded resume, skills, experience, or interview preparation!'
};

function formatInline(text) {
  const parts = [];
  const tokenRe = /(\*\*.*?\*\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match;
  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.substring(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith('**')) {
      parts.push(<strong key={match.index} className="text-white font-semibold">{token.slice(2, -2)}</strong>);
    } else {
      parts.push(
        <code key={match.index} className="px-1 py-0.5 rounded bg-white/[0.08] font-mono text-[11px] text-accent-bright">
          {token.slice(1, -1)}
        </code>
      );
    }
    lastIndex = tokenRe.lastIndex;
  }
  if (lastIndex < text.length) {
    parts.push(text.substring(lastIndex));
  }
  return parts.length > 0 ? parts : text;
}

function FormattedMessage({ text }) {
  if (!text || !text.trim()) {
    return (
      <p className="text-xs text-foreground-muted">
        I cannot find the answer in the uploaded candidate profile.
      </p>
    );
  }

  const lines = text.split('\n');
  const elements = [];

  lines.forEach((line, idx) => {
    const trimmed = line.trim();
    if (!trimmed) {
      elements.push(<div key={idx} className="h-2" />);
      return;
    }

    if (/^#{1,3}\s+/.test(trimmed)) {
      const headingText = trimmed.replace(/^#{1,3}\s+/, '');
      elements.push(
        <h4 key={idx} className="text-xs font-semibold text-white mt-2 mb-0.5">
          {formatInline(headingText)}
        </h4>
      );
    } else if (/^(\d+\.|[-*•])\s+/.test(trimmed)) {
      const itemText = trimmed.replace(/^(\d+\.|[-*•])\s+/, '');
      elements.push(
        <div key={idx} className="flex items-start gap-2 text-xs leading-relaxed text-foreground pl-1 my-0.5">
          <span className="text-accent mt-0.5 shrink-0">&bull;</span>
          <span>{formatInline(itemText)}</span>
        </div>
      );
    } else {
      elements.push(
        <p key={idx} className="text-xs leading-relaxed text-foreground my-1">
          {formatInline(trimmed)}
        </p>
      );
    }
  });

  return <div className="space-y-0.5">{elements}</div>;
}

export default function CareerChatView({ resumeId }) {
  const [query, setQuery] = useState('');
  const [messages, setMessages] = useState([INITIAL_MESSAGE]);
  const [loading, setLoading] = useState(false);
  const messagesEndRef = useRef(null);

  useEffect(() => {
    if (messages.length > 1 || loading) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, loading]);

  const handleSend = async (e) => {
    e.preventDefault();
    if (!query.trim() || !resumeId || loading) return;

    const historyPayload = messages
      .slice(1)
      .filter((m) => !m.isError && m.text && m.text.trim())
      .slice(-6)
      .map((m) => ({
        role: m.sender === 'user' ? 'user' : 'assistant',
        content: m.text.slice(0, 2000),
      }));

    const userMessage = { sender: 'user', text: query.trim() };
    setMessages((prev) => [...prev, userMessage]);
    const currentQuery = query.trim();
    setQuery('');
    setLoading(true);

    try {
      const response = await resumeApi.chat(resumeId, currentQuery, historyPayload);
      const finalAnswer =
        response?.answer?.trim() || 'I cannot find the answer in the uploaded candidate profile.';
      setMessages((prev) => [...prev, { sender: 'bot', text: finalAnswer }]);
    } catch (err) {
      setMessages((prev) => [...prev, { sender: 'bot', isError: true, text: `Sorry, I encountered an error: ${err.message}` }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <SpotlightCard className="p-6 md:p-7 flex flex-col h-full min-h-[440px]">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-4">
        <div>
          <div className="flex items-center gap-2.5 mb-1">
            <div className="p-2 rounded-lg bg-accent/10 border border-accent/20 text-accent">
              <MessageSquare size={18} />
            </div>
            <h2 className="text-lg font-semibold tracking-tight text-white">
              Career &amp; Resume Intelligence Chat
            </h2>
          </div>
          <p className="text-xs text-foreground-muted">
            Answers grounded in resume excerpts retrieved from the vector index.
          </p>
        </div>
        <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-mono tracking-wider uppercase bg-emerald-500/10 border border-emerald-500/20 text-emerald-400">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
          RAG Online
        </span>
      </div>

      {/* Messages Container */}
      <div className="flex-1 overflow-y-auto max-h-[320px] p-3 rounded-xl bg-[#09090c]/70 border border-white/[0.04] space-y-3 mb-4">
        {messages.map((msg, index) => {
          const isBot = msg.sender === 'bot';
          return (
            <div
              key={index}
              className={`flex items-start gap-2.5 ${isBot ? '' : 'flex-row-reverse'}`}
            >
              <div
                className={`p-1.5 rounded-lg shrink-0 ${
                  isBot
                    ? 'bg-accent/15 border border-accent/20 text-accent-bright'
                    : 'bg-white/[0.08] border border-white/10 text-white'
                }`}
              >
                {isBot ? <Bot size={15} /> : <User size={15} />}
              </div>

              <div
                className={`max-w-[85%] rounded-xl px-3.5 py-2.5 text-xs shadow-sm ${
                  isBot
                    ? 'bg-white/[0.04] border border-white/[0.06] text-foreground'
                    : 'bg-accent text-white font-medium border border-accent-bright/40 shadow-[0_0_15px_rgba(94,106,210,0.25)]'
                }`}
              >
                {isBot ? <FormattedMessage text={msg.text} /> : <p className="leading-relaxed">{msg.text}</p>}
              </div>
            </div>
          );
        })}

        {loading && (
          <div className="flex items-start gap-2.5">
            <div className="p-1.5 rounded-lg bg-accent/15 border border-accent/20 text-accent-bright shrink-0">
              <Bot size={15} />
            </div>
            <div className="rounded-xl px-3.5 py-2.5 bg-white/[0.04] border border-white/[0.06] text-foreground text-xs flex items-center gap-2">
              <Loader2 className="animate-spin text-accent" size={14} />
              <span className="text-foreground-muted">Retrieving relevant resume excerpts...</span>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input Row */}
      <form onSubmit={handleSend} className="space-y-1">
        <div className="relative flex items-center gap-2">
          <input
            type="text"
            maxLength={2000}
            placeholder="Ask: 'What are my top strengths?' or 'Draft an intro for a tech lead role'..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            disabled={loading}
            className="linear-input text-xs pr-11 py-2.5"
          />
          <button
            type="submit"
            disabled={loading || !query.trim()}
            className="absolute right-1.5 p-1.5 rounded-lg bg-accent hover:bg-accent-bright text-white disabled:opacity-40 disabled:hover:bg-accent transition-colors shadow-sm"
            title="Send query"
          >
            <Send size={14} />
          </button>
        </div>
        {query.length > 1500 && (
          <p className="text-[10px] font-mono text-foreground-subtle text-right">
            {query.length}/2000
          </p>
        )}
      </form>
    </SpotlightCard>
  );
}
