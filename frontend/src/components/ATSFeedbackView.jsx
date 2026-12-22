import React, { useState } from 'react';
import { resumeApi } from '../api/client';
import { Award, CheckCircle2, AlertTriangle, Lightbulb, Loader2, Sparkles, ShieldCheck, Layers, FileCode, RefreshCw } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

function getScoreTheme(score) {
  if (score >= 80) {
    return {
      textClass: 'text-emerald-400',
      bgClass: 'bg-emerald-500/10',
      borderClass: 'border-emerald-500/30',
      glowClass: 'shadow-[0_0_30px_rgba(16,185,129,0.2)]',
      label: 'ATS Optimized & High Readiness',
    };
  }
  if (score >= 60) {
    return {
      textClass: 'text-amber-400',
      bgClass: 'bg-amber-500/10',
      borderClass: 'border-amber-500/30',
      glowClass: 'shadow-[0_0_30px_rgba(245,158,11,0.2)]',
      label: 'Good Baseline - Adjustments Recommended',
    };
  }
  return {
    textClass: 'text-red-400',
    bgClass: 'bg-red-500/10',
    borderClass: 'border-red-500/30',
    glowClass: 'shadow-[0_0_30px_rgba(239,68,68,0.2)]',
    label: 'Requires Significant ATS Optimization',
  };
}

export default function ATSFeedbackView({ resumeId, initialFeedback = null }) {
  const [feedback, setFeedback] = useState(initialFeedback);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const fetchATSFeedback = async (force = false) => {
    if (!resumeId) return;
    setLoading(true);
    setError('');

    try {
      const res = await resumeApi.getATSFeedback(resumeId, force);
      setFeedback(res);
    } catch (err) {
      setError(err.message || 'Failed to analyze ATS readiness');
    } finally {
      setLoading(false);
    }
  };

  const theme = feedback ? getScoreTheme(feedback.score) : null;

  return (
    <SpotlightCard className="p-6 md:p-7 flex flex-col h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-5">
        <div>
          <div className="flex items-center gap-2.5 mb-1.5">
            <div className="p-2 rounded-lg bg-accent/10 border border-accent/20 text-accent">
              <Award size={18} />
            </div>
            <h2 className="text-lg font-semibold tracking-tight text-white">
              ATS Resume Analysis
            </h2>
          </div>
          <p className="text-xs text-foreground-muted">
            Review extracted structure, skills, completeness, and keyword coverage.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {feedback && (
            <button
              type="button"
              onClick={() => fetchATSFeedback(true)}
              disabled={loading}
              className="btn-ghost text-[11px] py-1 px-2"
              title="Re-run ATS evaluation"
            >
              <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
              <span>Re-analyze</span>
            </button>
          )}
          <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-mono tracking-wider uppercase bg-white/[0.05] border border-white/10 text-foreground-subtle">
            LLM Analysis
          </span>
        </div>
      </div>

      {/* Action CTA when not yet fetched */}
      {!feedback && !loading && (
        <div className="flex-1 flex flex-col items-center justify-center min-h-[220px] p-8 text-center border border-white/[0.06] rounded-xl bg-white/[0.01]">
          <div className="w-12 h-12 rounded-xl bg-accent/10 border border-accent/20 flex items-center justify-center text-accent mb-3">
            <Sparkles size={22} />
          </div>
          <h3 className="text-sm font-semibold text-white mb-1">Evaluate ATS Pass Likelihood</h3>
          <p className="text-xs text-foreground-muted max-w-sm mb-5">
            Analyze resume structure, skills presentation, completeness, and keyword coverage.
          </p>
          <button className="btn-primary text-xs" onClick={() => fetchATSFeedback(false)}>
            <Sparkles size={14} />
            <span>Generate ATS Analysis</span>
          </button>
        </div>
      )}

      {/* Loading State */}
      {loading && (
        <div className="flex-1 flex flex-col items-center justify-center min-h-[220px] text-center gap-3">
          <div className="relative">
            <div className="w-12 h-12 rounded-full border-2 border-accent/20 border-t-accent animate-spin" />
            <Loader2 className="absolute inset-0 m-auto text-accent animate-pulse" size={20} />
          </div>
          <p className="text-xs font-medium text-white">Analyzing resume content...</p>
          <p className="text-[11px] text-foreground-muted">Checking formatting, skill density, and completeness</p>
        </div>
      )}

      {/* Error Alert */}
      {error && (
        <div className="mt-4 flex items-center gap-2.5 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
          <AlertTriangle size={16} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Results View */}
      {feedback && theme && (
        <div className="space-y-5">
          {/* Score Display Card */}
          <div className={`flex flex-col sm:flex-row items-center gap-5 p-5 rounded-xl border ${theme.borderClass} ${theme.bgClass} ${theme.glowClass} transition-all duration-300`}>
            <div className="relative flex items-center justify-center w-20 h-20 rounded-2xl bg-[#0a0a0e] border border-white/10 shrink-0">
              <span className={`text-3xl font-bold font-mono tracking-tight ${theme.textClass}`}>
                {Math.round(feedback.score)}
              </span>
              <span className="absolute bottom-2 text-[10px] text-foreground-subtle font-mono">/100</span>
            </div>
            <div className="text-center sm:text-left">
              <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2 mb-1">
                <ShieldCheck size={16} className={theme.textClass} />
                <h3 className="text-sm font-semibold text-white">{theme.label}</h3>
                {typeof feedback.deterministic_score === 'number' && (
                  <span className="px-2 py-0.5 rounded-md text-[10px] font-mono bg-[#0a0a0e] border border-white/10 text-foreground-subtle">
                    Parsability: {Math.round(feedback.deterministic_score)}/100
                  </span>
                )}
              </div>
              <p className="text-xs text-foreground-muted">
                AI-generated guidance based on the extracted resume text and structured profile.
              </p>
            </div>
          </div>

          {Array.isArray(feedback.parsability_warnings) && feedback.parsability_warnings.length > 0 && (
            <div className="p-3.5 rounded-xl bg-amber-500/[0.06] border border-amber-500/20">
              <div className="flex items-center gap-2 mb-2 text-amber-400">
                <AlertTriangle size={15} />
                <h4 className="text-xs font-semibold text-white uppercase tracking-wider font-mono">
                  Deterministic Parsability Checks
                </h4>
              </div>
              <ul className="space-y-1">
                {feedback.parsability_warnings.map((warn, idx) => (
                  <li key={idx} className="text-xs text-amber-200/85 flex items-start gap-2">
                    <span className="text-amber-400 mt-0.5 shrink-0">&bull;</span>
                    <span>{warn}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* 3 Categories Grid */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06] flex flex-col">
              <div className="flex items-center gap-2 mb-2 text-emerald-400">
                <FileCode size={15} />
                <span className="text-xs font-semibold text-white">Structure &amp; Layout</span>
              </div>
              <p className="text-xs text-foreground-muted leading-relaxed flex-1">
                {feedback.formatting_feedback}
              </p>
            </div>

            <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06] flex flex-col">
              <div className="flex items-center gap-2 mb-2 text-indigo-400">
                <Layers size={15} />
                <span className="text-xs font-semibold text-white">Skill Density</span>
              </div>
              <p className="text-xs text-foreground-muted leading-relaxed flex-1">
                {feedback.skills_feedback}
              </p>
            </div>

            <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06] flex flex-col">
              <div className="flex items-center gap-2 mb-2 text-amber-400">
                <CheckCircle2 size={15} />
                <span className="text-xs font-semibold text-white">Completeness</span>
              </div>
              <p className="text-xs text-foreground-muted leading-relaxed flex-1">
                {feedback.completeness_feedback}
              </p>
            </div>
          </div>

          {/* Actionable Suggestions */}
          {feedback.suggestions && feedback.suggestions.length > 0 && (
            <div className="p-4 rounded-xl bg-accent/[0.04] border border-accent/20">
              <div className="flex items-center gap-2 mb-3 text-accent-bright">
                <Lightbulb size={16} />
                <h4 className="text-xs font-semibold text-white uppercase tracking-wider font-mono">
                  Actionable Recommendations
                </h4>
              </div>
              <ul className="space-y-2">
                {feedback.suggestions.map((sugg, idx) => (
                  <li key={idx} className="flex items-start gap-2.5 text-xs text-foreground-muted">
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-accent mt-1.5 shrink-0" />
                    <span>{sugg}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </SpotlightCard>
  );
}
