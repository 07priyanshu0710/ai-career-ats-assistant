import React, { useState, useEffect, useCallback } from 'react';
import { resumeApi } from '../api/client';
import { Target, Sparkles, Loader2, AlertCircle, Compass, Plus, Trash2, History, CheckCircle2 } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

function getScoreColor(score) {
  if (score >= 75) return { bar: 'bg-emerald-500', text: 'text-emerald-400', border: 'border-emerald-500/30' };
  if (score >= 50) return { bar: 'bg-amber-500', text: 'text-amber-400', border: 'border-amber-500/30' };
  return { bar: 'bg-red-500', text: 'text-red-400', border: 'border-red-500/30' };
}

export default function JDMatchView({ resumeId, targetJD, onTargetJDChange }) {
  const [batchMode, setBatchMode] = useState(false);
  const [localJD, setLocalJD] = useState('');
  const jobDescription = targetJD !== undefined ? targetJD : localJD;
  const setJobDescription = onTargetJDChange || setLocalJD;
  const [batchJDs, setBatchJDs] = useState(['', '']);
  const [results, setResults] = useState([]);
  const [history, setHistory] = useState([]);
  const [showHistory, setShowHistory] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadHistory = useCallback(async () => {
    if (!resumeId) return;
    try {
      const items = await resumeApi.matchHistory(resumeId);
      setHistory(Array.isArray(items) ? items : []);
    } catch {
      // Keep match form usable even if history fetch fails
    }
  }, [resumeId]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const nonEmptyBatch = batchJDs.map((j) => j.trim()).filter(Boolean);

  const handleAddJD = () => {
    if (batchJDs.length < 5) {
      setBatchJDs((prev) => [...prev, '']);
    }
  };

  const handleRemoveJD = (idx) => {
    if (batchJDs.length <= 1) return;
    setBatchJDs((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleBatchChange = (idx, value) => {
    setBatchJDs((prev) => prev.map((item, i) => (i === idx ? value : item)));
  };

  const handleMatch = async (e) => {
    e.preventDefault();
    if (!resumeId) return;

    setLoading(true);
    setError('');

    try {
      if (!batchMode) {
        if (!jobDescription.trim()) return;
        const matchRes = await resumeApi.matchJD(resumeId, jobDescription);
        setResults([
          {
            index: 0,
            job_description_preview: 'Target Job Description',
            match_score: matchRes.match_score,
            deterministic_score: matchRes.deterministic_score,
            evaluation_reasoning: matchRes.evaluation_reasoning,
            matched_skills: matchRes.matched_skills || [],
            missing_keywords: matchRes.missing_keywords || [],
          },
        ]);
        loadHistory();
      } else {
        if (nonEmptyBatch.length === 0) return;
        if (nonEmptyBatch.length === 1) {
          const matchRes = await resumeApi.matchJD(resumeId, nonEmptyBatch[0]);
          setResults([
            {
              index: 0,
              job_description_preview: nonEmptyBatch[0].slice(0, 90),
              match_score: matchRes.match_score,
              deterministic_score: matchRes.deterministic_score,
              evaluation_reasoning: matchRes.evaluation_reasoning,
              matched_skills: matchRes.matched_skills || [],
              missing_keywords: matchRes.missing_keywords || [],
            },
          ]);
          loadHistory();
        } else {
          const batchRes = await resumeApi.matchJDs(resumeId, nonEmptyBatch);
          const sorted = [...(batchRes?.results || [])].sort(
            (a, b) => b.match_score - a.match_score
          );
          setResults(sorted);
        }
      }
    } catch (err) {
      setError(err.message || 'Failed to match job description');
    } finally {
      setLoading(false);
    }
  };

  const canSubmit = batchMode ? nonEmptyBatch.length > 0 : Boolean(jobDescription.trim());

  return (
    <SpotlightCard className="p-6 md:p-7 flex flex-col h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-4">
        <div>
          <div className="flex items-center gap-2.5 mb-1.5">
            <div className="p-2 rounded-lg bg-accent/10 border border-accent/20 text-accent">
              <Target size={18} />
            </div>
            <h2 className="text-lg font-semibold tracking-tight text-white">
              Job Description Compatibility
            </h2>
          </div>
          <p className="text-xs text-foreground-muted">
            Compare resume evidence against 1 role or batch-compare up to 5 JDs in 1 API call.
          </p>
        </div>

        {/* Mode toggle */}
        <div className="flex p-0.5 rounded-lg bg-[#0c0c10] border border-white/[0.08] shrink-0">
          <button
            type="button"
            onClick={() => { setBatchMode(false); setError(''); }}
            className={`px-2.5 py-1 text-[11px] font-mono rounded-md transition-colors ${
              !batchMode ? 'bg-accent/20 text-accent-bright' : 'text-foreground-muted hover:text-white'
            }`}
          >
            Single
          </button>
          <button
            type="button"
            onClick={() => { setBatchMode(true); setError(''); }}
            className={`px-2.5 py-1 text-[11px] font-mono rounded-md transition-colors ${
              batchMode ? 'bg-accent/20 text-accent-bright' : 'text-foreground-muted hover:text-white'
            }`}
          >
            Batch (≤5)
          </button>
        </div>
      </div>

      {/* Form */}
      <form onSubmit={handleMatch} className="space-y-3.5 mb-5">
        {!batchMode ? (
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label htmlFor="jd-single-input" className="block text-xs font-medium text-foreground-muted">
                Target Job Description Requirements
              </label>
              <span className="text-[10px] font-mono text-foreground-subtle">
                {jobDescription.length}/10000
              </span>
            </div>
            <textarea
              id="jd-single-input"
              rows={4}
              maxLength={10000}
              required
              placeholder="Paste role requirements e.g. Senior Frontend Engineer with Next.js, TypeScript, Tailwind, and GraphQL experience..."
              value={jobDescription}
              onChange={(e) => setJobDescription(e.target.value)}
              className="linear-input text-xs sm:text-sm font-sans resize-y min-h-[90px]"
            />
          </div>
        ) : (
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-foreground-muted">
                Job Descriptions ({nonEmptyBatch.length}/5 filled)
              </span>
              {batchJDs.length < 5 && (
                <button
                  type="button"
                  onClick={handleAddJD}
                  className="inline-flex items-center gap-1 text-[11px] font-mono text-accent-bright hover:text-white"
                >
                  <Plus size={12} />
                  <span>Add JD</span>
                </button>
              )}
            </div>
            <div className="space-y-2 max-h-[220px] overflow-y-auto pr-1">
              {batchJDs.map((jd, idx) => (
                <div key={idx} className="flex items-start gap-2">
                  <textarea
                    rows={2}
                    maxLength={10000}
                    placeholder={`Job Description #${idx + 1}...`}
                    value={jd}
                    onChange={(e) => handleBatchChange(idx, e.target.value)}
                    className="linear-input text-xs font-sans resize-y min-h-[54px]"
                  />
                  {batchJDs.length > 1 && (
                    <button
                      type="button"
                      onClick={() => handleRemoveJD(idx)}
                      className="p-2 rounded-lg text-foreground-subtle hover:text-red-400 hover:bg-red-500/10 mt-1"
                      title="Remove JD"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2.5 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
            <AlertCircle size={16} className="shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <button
          type="submit"
          disabled={loading || !canSubmit}
          className="btn-primary w-full py-2.5 text-xs font-medium"
        >
          {loading ? (
            <>
              <Loader2 className="animate-spin" size={16} />
              <span>Analyzing Role Alignment...</span>
            </>
          ) : (
            <>
              <Sparkles size={16} />
              <span>
                {batchMode && nonEmptyBatch.length > 1
                  ? `Compare ${nonEmptyBatch.length} Roles (1 API Call)`
                  : 'Calculate Role Alignment'}
              </span>
            </>
          )}
        </button>
      </form>

      {/* Match Result Display */}
      {results.length > 0 && (
        <div className="pt-4 border-t border-white/[0.06] space-y-4 max-h-[380px] overflow-y-auto pr-1">
          {results.map((item, idx) => {
            const scoreTheme = getScoreColor(item.match_score);
            return (
              <div key={`${item.index}-${idx}`} className="space-y-2.5">
                <div className={`p-4 rounded-xl bg-white/[0.02] border ${scoreTheme.border}`}>
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <Compass size={16} className={`${scoreTheme.text} shrink-0`} />
                      <span className="text-xs font-semibold text-white truncate">
                        {results.length > 1
                          ? `#${item.index + 1}: ${item.job_description_preview}`
                          : 'Role Compatibility'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      {typeof item.deterministic_score === 'number' && (
                        <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-white/[0.04] border border-white/10 text-foreground-subtle">
                          Keywords {Math.round(item.deterministic_score)}%
                        </span>
                      )}
                      <span className={`text-lg font-bold font-mono ${scoreTheme.text}`}>
                        {Math.round(item.match_score)}%
                      </span>
                    </div>
                  </div>

                  {/* Progress bar */}
                  <div className="w-full h-2 rounded-full bg-white/[0.06] overflow-hidden">
                    <div
                      className={`h-full ${scoreTheme.bar} transition-all duration-700 ease-expo-out rounded-full shadow-[0_0_12px_currentColor]`}
                      style={{ width: `${Math.max(4, Math.min(100, item.match_score))}%` }}
                    />
                  </div>
                </div>

                {/* Keyword Gap Breakdown */}
                {((item.matched_skills && item.matched_skills.length > 0) ||
                  (item.missing_keywords && item.missing_keywords.length > 0)) && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    {item.matched_skills?.length > 0 && (
                      <div className="p-3 rounded-xl bg-emerald-500/[0.04] border border-emerald-500/20">
                        <p className="text-[10px] font-mono uppercase tracking-wider text-emerald-400 mb-1.5 flex items-center gap-1">
                          <CheckCircle2 size={11} />
                          <span>Matched Skills ({item.matched_skills.length})</span>
                        </p>
                        <div className="flex flex-wrap gap-1">
                          {item.matched_skills.map((skill, sIdx) => (
                            <span key={sIdx} className="px-2 py-0.5 rounded text-[11px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                              {skill}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                    {item.missing_keywords?.length > 0 && (
                      <div className="p-3 rounded-xl bg-amber-500/[0.04] border border-amber-500/20">
                        <p className="text-[10px] font-mono uppercase tracking-wider text-amber-400 mb-1.5">
                          Missing Keywords ({item.missing_keywords.length})
                        </p>
                        <div className="flex flex-wrap gap-1">
                          {item.missing_keywords.map((kw, kIdx) => (
                            <span key={kIdx} className="px-2 py-0.5 rounded text-[11px] font-mono bg-amber-500/10 text-amber-300 border border-amber-500/20">
                              {kw}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Evaluation Reasoning */}
                <div className="p-4 rounded-xl bg-[#09090d] border border-white/[0.04]">
                  <h4 className="text-xs font-semibold text-white uppercase tracking-wider font-mono mb-2">
                    Synthesis &amp; Gap Analysis
                  </h4>
                  <p className="text-xs text-foreground-muted leading-relaxed whitespace-pre-line">
                    {item.evaluation_reasoning}
                  </p>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Saved Match History */}
      {history.length > 0 && (
        <div className="mt-4 pt-3 border-t border-white/[0.06]">
          <button
            type="button"
            onClick={() => setShowHistory((prev) => !prev)}
            className="inline-flex items-center gap-1.5 text-xs font-mono text-foreground-muted hover:text-white transition-colors"
          >
            <History size={13} className="text-accent" />
            <span>{showHistory ? 'Hide' : 'Show'} Saved JD Evaluations ({history.length})</span>
          </button>

          {showHistory && (
            <div className="mt-3 space-y-2 max-h-[220px] overflow-y-auto pr-1">
              {history.map((item) => (
                <div
                  key={item.id}
                  className="p-3 rounded-xl bg-[#09090d] border border-white/[0.06] flex items-start justify-between gap-3"
                >
                  <div
                    className="min-w-0 flex-1 cursor-pointer"
                    onClick={() =>
                      setResults([
                        {
                          index: 0,
                          job_description_preview: item.job_description_preview,
                          match_score: item.match_score,
                          deterministic_score: item.deterministic_score,
                          evaluation_reasoning: item.evaluation_reasoning,
                          matched_skills: item.matched_skills || [],
                          missing_keywords: item.missing_keywords || [],
                        },
                      ])
                    }
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs text-white font-medium truncate">
                        {item.job_description_preview}
                      </p>
                      <span className="text-xs font-mono text-accent-bright shrink-0">
                        {Math.round(item.match_score)}%
                      </span>
                    </div>
                    <p className="text-[11px] text-foreground-muted line-clamp-2 mt-0.5">
                      {item.evaluation_reasoning}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await resumeApi.deleteMatchHistory(resumeId, item.id);
                        setHistory((prev) => prev.filter((h) => h.id !== item.id));
                      } catch (err) {
                        setError(err.message || 'Failed to delete saved match.');
                      }
                    }}
                    className="p-1.5 rounded-lg text-foreground-subtle hover:text-red-400 hover:bg-red-500/10 shrink-0"
                    title="Delete saved match"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </SpotlightCard>
  );
}
