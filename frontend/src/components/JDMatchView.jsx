import React, { useState } from 'react';
import { resumeApi } from '../api/client';
import { Target, Sparkles, Loader2, AlertCircle, Compass, Plus, Trash2 } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

function getScoreColor(score) {
  if (score >= 75) return { bar: 'bg-emerald-500', text: 'text-emerald-400', border: 'border-emerald-500/30' };
  if (score >= 50) return { bar: 'bg-amber-500', text: 'text-amber-400', border: 'border-amber-500/30' };
  return { bar: 'bg-red-500', text: 'text-red-400', border: 'border-red-500/30' };
}

export default function JDMatchView({ resumeId }) {
  const [batchMode, setBatchMode] = useState(false);
  const [jobDescription, setJobDescription] = useState('');
  const [batchJDs, setBatchJDs] = useState(['', '']);
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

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
            evaluation_reasoning: matchRes.evaluation_reasoning,
          },
        ]);
      } else {
        if (nonEmptyBatch.length === 0) return;
        if (nonEmptyBatch.length === 1) {
          const matchRes = await resumeApi.matchJD(resumeId, nonEmptyBatch[0]);
          setResults([
            {
              index: 0,
              job_description_preview: nonEmptyBatch[0].slice(0, 90),
              match_score: matchRes.match_score,
              evaluation_reasoning: matchRes.evaluation_reasoning,
            },
          ]);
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
            <label className="block text-xs font-medium text-foreground-muted mb-1.5">
              Target Job Description Requirements
            </label>
            <textarea
              rows={4}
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
                    <span className={`text-lg font-bold font-mono shrink-0 ${scoreTheme.text}`}>
                      {Math.round(item.match_score)}%
                    </span>
                  </div>

                  {/* Progress bar */}
                  <div className="w-full h-2 rounded-full bg-white/[0.06] overflow-hidden">
                    <div
                      className={`h-full ${scoreTheme.bar} transition-all duration-700 ease-expo-out rounded-full shadow-[0_0_12px_currentColor]`}
                      style={{ width: `${Math.max(4, Math.min(100, item.match_score))}%` }}
                    />
                  </div>
                </div>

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
    </SpotlightCard>
  );
}
