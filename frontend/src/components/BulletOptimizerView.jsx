import React, { useState, useMemo } from 'react';
import { resumeApi, triggerBlobDownload } from '../api/client';
import { Wand2, Copy, Check, Sparkles, TrendingUp, Target, Zap, Loader2, ListPlus, Download, ArrowRight } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

function extractExperienceBullets(parsedProfile) {
  if (!parsedProfile || !Array.isArray(parsedProfile.experience)) return [];
  const bullets = [];
  for (const exp of parsedProfile.experience) {
    const desc = (exp?.description || '').trim();
    if (!desc) continue;
    // Split on newlines or bullet markers first; only split sentences after a
    // non-abbreviation word ending in [.!?] followed by whitespace + uppercase/bullet.
    const rawLines = desc.includes('\n')
      ? desc.split(/\n+/)
      : desc.split(/(?<!\be\.g|\bi\.e|\betc|\bvs|\bDr|\bMr|\bMs)(?<=[.!?])\s+(?=[A-Z\-\*\u2022])/);
    const parts = rawLines
      .map((s) => s.replace(/^[\-\*\u2022\d\.\)\s]+/, '').trim())
      .filter((s) => s.length >= 12);
    for (const p of parts) {
      if (bullets.length < 10) bullets.push(p);
    }
    if (bullets.length >= 10) break;
  }
  return bullets;
}

export default function BulletOptimizerView({ resumeId, parsedProfile, sharedTargetJD, onTargetJDChange }) {
  const [bulletInput, setBulletInput] = useState('');
  const [localTargetJD, setLocalTargetJD] = useState('');
  const targetJD = sharedTargetJD !== undefined ? sharedTargetJD : localTargetJD;
  const setTargetJD = onTargetJDChange || setLocalTargetJD;
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState(null);
  const [results, setResults] = useState([]);
  const [copiedKey, setCopiedKey] = useState(null);
  const [selectedRewrites, setSelectedRewrites] = useState({});

  const importedBullets = useMemo(() => extractExperienceBullets(parsedProfile), [parsedProfile]);

  const parsedLines = useMemo(
    () =>
      bulletInput
        .split('\n')
        .map((line) => line.replace(/^[\-\*\u2022]\s*/, '').trim())
        .filter(Boolean),
    [bulletInput]
  );

  const handleImportBullets = () => {
    if (importedBullets.length === 0) return;
    setBulletInput(importedBullets.join('\n'));
    setError(null);
  };

  const handleOptimize = async (e) => {
    e.preventDefault();
    if (parsedLines.length === 0) {
      setError('Please enter at least one resume bullet point to optimize.');
      return;
    }
    if (parsedLines.length > 10) {
      setError('Batch optimization supports up to 10 bullet points per call.');
      return;
    }
    if (parsedLines.some((line) => line.length > 2000)) {
      setError('Each bullet point must be 2,000 characters or fewer.');
      return;
    }

    setLoading(true);
    setError(null);
    setSelectedRewrites({});

    try {
      if (parsedLines.length === 1) {
        const res = await resumeApi.optimizeBullet(resumeId, parsedLines[0], targetJD);
        setResults([res]);
      } else {
        const res = await resumeApi.optimizeBullets(resumeId, parsedLines, targetJD);
        setResults(Array.isArray(res?.results) ? res.results : []);
      }
    } catch (err) {
      setError(err.message || 'Failed to generate bullet variations.');
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = (text, key) => {
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const toggleSelectRewrite = (original, rewritten) => {
    setSelectedRewrites((prev) => {
      if (prev[original] === rewritten) {
        const next = { ...prev };
        delete next[original];
        return next;
      }
      return { ...prev, [original]: rewritten };
    });
  };

  const tailoredPairs = Object.entries(selectedRewrites).map(([original, rewritten]) => ({
    original,
    rewritten,
  }));

  const handleExportDocx = async () => {
    if (!resumeId || exporting) return;
    setExporting(true);
    setError(null);
    try {
      const blob = await resumeApi.exportDocx(resumeId, tailoredPairs);
      triggerBlobDownload(blob, `resume-${resumeId}-tailored.docx`);
    } catch (err) {
      setError(err.message || 'Failed to export DOCX resume.');
    } finally {
      setExporting(false);
    }
  };

  const getBadgeForType = (type) => {
    const lower = (type || '').toLowerCase();
    if (lower.includes('metric') || lower.includes('impact')) {
      return {
        icon: <TrendingUp size={14} className="text-emerald-400" />,
        label: type,
        className: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
      };
    }
    if (lower.includes('star') || lower.includes('action')) {
      return {
        icon: <Zap size={14} className="text-accent-bright" />,
        label: type,
        className: 'border-accent/30 bg-accent/10 text-accent-bright',
      };
    }
    return {
      icon: <Target size={14} className="text-amber-400" />,
      label: type,
      className: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
    };
  };

  return (
    <SpotlightCard className="p-6 md:p-7 flex flex-col h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-5">
        <div>
          <div className="flex items-center gap-2.5 mb-1.5">
            <div className="p-2 rounded-lg bg-accent/10 border border-accent/20 text-accent">
              <Wand2 size={18} />
            </div>
            <h2 className="text-lg font-semibold tracking-tight text-white">
              AI Bullet Optimizer (STAR Method)
            </h2>
          </div>
          <p className="text-xs text-foreground-muted">
            Optimize 1 to 10 bullets in a single API call with placeholders for missing metrics.
          </p>
        </div>
        <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-mono tracking-wider uppercase bg-white/[0.05] border border-white/10 text-foreground-subtle">
          {parsedLines.length > 1 ? `Batch (${parsedLines.length})` : 'STAR Framework'}
        </span>
      </div>

      {/* Input Form */}
      <form onSubmit={handleOptimize} className="space-y-3.5 mb-6">
        <div>
          <div className="flex items-center justify-between mb-1.5 gap-2">
            <label className="block text-xs font-medium text-foreground-muted">
              Bullet Point(s) — one per line (max 10) <span className="text-accent">*</span>
            </label>
            {importedBullets.length > 0 && (
              <button
                type="button"
                onClick={handleImportBullets}
                className="inline-flex items-center gap-1 text-[11px] font-mono text-accent-bright hover:text-white transition-colors"
              >
                <ListPlus size={12} />
                <span>Import from Resume ({importedBullets.length})</span>
              </button>
            )}
          </div>
          <textarea
            rows={3}
            maxLength={20000}
            required
            placeholder={'Worked on backend microservices and helped improve database queries.\nLed migration of legacy cron jobs to async workers.'}
            value={bulletInput}
            onChange={(e) => setBulletInput(e.target.value)}
            className="linear-input text-xs sm:text-sm font-sans resize-y min-h-[80px]"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-foreground-muted mb-1.5 flex items-center justify-between">
            <span>Target Role or Keywords</span>
            <span className="text-[10px] font-mono text-foreground-subtle">
              Optional &bull; {targetJD.length}/3000
            </span>
          </label>
          <textarea
            rows={2}
            maxLength={3000}
            placeholder="e.g. High-throughput distributed systems, PostgreSQL query plan optimization..."
            value={targetJD}
            onChange={(e) => setTargetJD(e.target.value)}
            className="linear-input text-xs sm:text-sm font-sans resize-y min-h-[50px]"
          />
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={loading || parsedLines.length === 0}
          className="btn-primary w-full py-2.5 text-xs font-medium"
        >
          {loading ? (
            <>
              <Loader2 className="animate-spin" size={16} />
              <span>Generating STAR Variations...</span>
            </>
          ) : (
            <>
              <Sparkles size={16} />
              <span>
                {parsedLines.length > 1
                  ? `Batch Optimize ${parsedLines.length} Bullets (1 API Call)`
                  : 'Rewrite & Optimize Achievement'}
              </span>
            </>
          )}
        </button>
      </form>

      {/* Results Variations */}
      {results.length > 0 && (
        <div className="space-y-5 pt-4 border-t border-white/[0.06] max-h-[540px] overflow-y-auto pr-1">
          {results.map((group, groupIdx) => (
            <div key={groupIdx} className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-white uppercase tracking-wider font-mono flex items-center gap-1.5">
                  <Sparkles size={14} className="text-amber-400" />
                  <span>
                    {results.length > 1
                      ? `Bullet #${groupIdx + 1}: ${group.original_bullet.slice(0, 60)}${group.original_bullet.length > 60 ? '...' : ''}`
                      : 'Generated Variations'}
                  </span>
                </h3>
                {groupIdx === 0 && (
                  <span className="text-[10px] font-mono text-foreground-subtle shrink-0">
                    Click copy
                  </span>
                )}
              </div>

              <div className="space-y-3">
                {(group.optimized_variations || []).map((item, idx) => {
                  const badge = getBadgeForType(item.type);
                  const key = `${groupIdx}-${idx}`;
                  const isCopied = copiedKey === key;

                  return (
                    <div
                      key={key}
                      className="p-4 rounded-xl bg-white/[0.02] border border-white/[0.06] hover:border-white/10 transition-all duration-200"
                    >
                      <div className="flex items-center justify-between gap-2 mb-2.5">
                        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-mono border ${badge.className}`}>
                          {badge.icon}
                          <span>{badge.label}</span>
                        </span>

                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => toggleSelectRewrite(group.original_bullet, item.rewritten_bullet)}
                            className={`btn-ghost text-xs px-2 py-1 ${
                              selectedRewrites[group.original_bullet] === item.rewritten_bullet
                                ? 'text-accent-bright bg-accent/15 border border-accent/30'
                                : ''
                            }`}
                          >
                            <span>
                              {selectedRewrites[group.original_bullet] === item.rewritten_bullet
                                ? 'Selected for Export'
                                : 'Use in Export'}
                            </span>
                          </button>

                          <button
                            type="button"
                            onClick={() => handleCopy(item.rewritten_bullet, key)}
                            className={`btn-ghost text-xs px-2.5 py-1 ${
                              isCopied ? 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20' : ''
                            }`}
                          >
                            {isCopied ? (
                              <>
                                <Check size={13} />
                                <span>Copied</span>
                              </>
                            ) : (
                              <>
                                <Copy size={13} />
                                <span>Copy</span>
                              </>
                            )}
                          </button>
                        </div>
                      </div>

                      <p className="text-xs sm:text-sm text-foreground leading-relaxed mb-3">
                        {item.rewritten_bullet}
                      </p>

                      {item.improvement_explanation && (
                        <div className="p-2.5 rounded-lg bg-[#0a0a0d] border border-white/[0.04] text-[11px] text-foreground-muted">
                          <strong className="text-foreground">Why it works:</strong> {item.improvement_explanation}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}

          {tailoredPairs.length > 0 && (
            <div className="p-4 rounded-xl bg-accent/[0.05] border border-accent/25 space-y-3">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h4 className="text-xs font-semibold text-white uppercase tracking-wider font-mono">
                    Tailored Resume Diff ({tailoredPairs.length} applied)
                  </h4>
                  <p className="text-[11px] text-foreground-muted">
                    Single-column ATS-safe DOCX export replaces matched bullets automatically.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleExportDocx}
                  disabled={exporting}
                  className="btn-primary text-xs py-1.5 px-3 shrink-0"
                >
                  {exporting ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
                  <span>Export Tailored DOCX</span>
                </button>
              </div>
              <div className="space-y-2">
                {tailoredPairs.map((pair, pIdx) => (
                  <div key={pIdx} className="p-2.5 rounded-lg bg-[#09090d] border border-white/[0.06] text-[11px] space-y-1">
                    <p className="text-red-300/80 line-through">{pair.original}</p>
                    <p className="text-emerald-300 flex items-start gap-1.5">
                      <ArrowRight size={12} className="shrink-0 mt-0.5" />
                      <span>{pair.rewritten}</span>
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </SpotlightCard>
  );
}
