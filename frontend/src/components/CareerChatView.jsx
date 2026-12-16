import React, { useState, useEffect, useRef } from 'react';
import { resumeApi } from '../api/client';
import { MessageSquare, Send, Bot, User, Loader2 } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

const INITIAL_MESSAGE = {
  sender: 'bot',
  text: 'Hello! I am your Career Advisor. Ask me anything about your uploaded resume, skills, experience, or interview preparation!'
};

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

    const parts = [];
    let lastIndex = 0;
    const regex = /\*\*(.*?)\*\*/g;
    let match;

    while ((match = regex.exec(trimmed)) !== null) {
      if (match.index > lastIndex) {
        parts.push(trimmed.substring(lastIndex, match.index));
      }
      parts.push(<strong key={match.index} className="text-white font-semibold">{match[1]}</strong>);
      lastIndex = regex.lastIndex;
    }
    if (lastIndex < trimmed.length) {
      parts.push(trimmed.substring(lastIndex));
    }

    const content = parts.length > 0 ? parts : trimmed;

    if (/^(\d+\.|\-|\*)\s/.test(trimmed)) {
      elements.push(
        <div key={idx} className="flex items-start gap-2 text-xs leading-relaxed text-foreground pl-1 my-0.5">
          <span className="text-accent mt-0.5 shrink-0">&bull;</span>
          <span>{content}</span>
        </div>
      );
    } else {
      elements.push(
        <p key={idx} className="text-xs leading-relaxed text-foreground my-1">
          {content}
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
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  const handleSend = async (e) => {
    e.preventDefault();
    if (!query.trim() || !resumeId || loading) return;

    const userMessage = { sender: 'user', text: query.trim() };
    setMessages((prev) => [...prev, userMessage]);
    const currentQuery = query.trim();
    setQuery('');
    setLoading(true);

    try {
      const res = await resumeApi.chat(resumeId, currentQuery);
      const answerText = res?.answer?.trim() || 'I cannot find the answer in the uploaded candidate profile.';
      const botMessage = { sender: 'bot', text: answerText };
      setMessages((prev) => [...prev, botMessage]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { sender: 'bot', text: `Sorry, I encountered an error: ${err.message}` }
      ]);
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
      <form onSubmit={handleSend} className="relative flex items-center gap-2">
        <input
          type="text"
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
      </form>
    </SpotlightCard>
  );
}
