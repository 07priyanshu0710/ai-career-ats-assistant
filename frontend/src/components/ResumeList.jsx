import React, { useState, useEffect, useCallback, useRef } from 'react';
import { resumeApi } from '../api/client';
import { FolderOpen, FileText, Trash2, Loader2, RefreshCw, CheckCircle2, ChevronRight } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

export default function ResumeList({ activeResumeId, refreshKey = 0, onSelect, onDelete }) {
  const [resumes, setResumes] = useState([]);
  const [loading, setLoading] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [error, setError] = useState('');
  const selectSeqRef = useRef(0);

  const loadResumes = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await resumeApi.list();
      setResumes(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message || 'Failed to load your resumes');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadResumes();
  }, [loadResumes, refreshKey]);

  const handleSelect = async (resumeId) => {
    const requestSeq = ++selectSeqRef.current;
    setError('');
    try {
      const detail = await resumeApi.get(resumeId);
      if (selectSeqRef.current === requestSeq) {
        onSelect(detail);
      }
    } catch (err) {
      if (selectSeqRef.current === requestSeq) {
        setError(err.message || 'Failed to load resume details');
      }
    }
  };

  const handleDelete = async (resumeId, e) => {
    e.stopPropagation();
    if (deletingId === resumeId) return;
    if (confirmDeleteId !== resumeId) {
      setConfirmDeleteId(resumeId);
      return;
    }
    setError('');
    setDeletingId(resumeId);
    try {
      await resumeApi.remove(resumeId);
      setResumes((prev) => prev.filter((r) => r.id !== resumeId));
      setConfirmDeleteId(null);
      onDelete(resumeId);
    } catch (err) {
      setError(err.message || 'Failed to delete resume');
    } finally {
      setDeletingId(null);
    }
  };

  const formatDate = (iso) => {
    if (!iso) return '';
    try {
      return new Date(iso).toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric'
      });
    } catch {
      return '';
    }
  };

  return (
    <SpotlightCard className="p-6 md:p-7 flex flex-col h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-5">
        <div>
          <div className="flex items-center gap-2.5 mb-1.5">
            <div className="p-2 rounded-lg bg-accent/10 border border-accent/20 text-accent">
              <FolderOpen size={18} />
            </div>
            <h2 className="text-lg font-semibold tracking-tight text-white">
              Candidate Library
            </h2>
          </div>
          <p className="text-xs text-foreground-muted">
            Select an indexed resume to inspect ATS metrics, analyze match rates, and converse.
          </p>
        </div>
        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-mono bg-white/[0.05] border border-white/10 text-foreground-muted">
          {resumes.length} {resumes.length === 1 ? 'file' : 'files'}
        </span>
      </div>

      {/* Error Alert */}
      {error && (
        <div className="mb-4 flex items-center gap-2.5 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
          <span>{error}</span>
        </div>
      )}

      {/* Loading state */}
      {loading && resumes.length === 0 && (
        <div className="flex-1 flex flex-col items-center justify-center min-h-[160px] text-foreground-muted text-xs gap-2.5">
          <Loader2 className="animate-spin text-accent" size={24} />
          <p>Retrieving library records...</p>
        </div>
      )}

      {/* Empty State */}
      {!loading && resumes.length === 0 && (
        <div className="flex-1 flex flex-col items-center justify-center min-h-[160px] p-6 text-center border border-white/[0.06] rounded-xl bg-white/[0.01]">
          <FileText className="text-foreground-muted/40 mb-2" size={28} />
          <p className="text-xs font-medium text-foreground-muted">No candidate files loaded yet</p>
          <p className="text-[11px] text-foreground-subtle mt-1">Upload a resume on the left to begin</p>
        </div>
      )}

      {/* Resumes List */}
      {resumes.length > 0 && (
        <div className="flex-1 overflow-y-auto max-h-[260px] pr-1 space-y-2 select-none">
          {resumes.map((resume) => {
            const isActive = resume.id === activeResumeId;
            return (
              <div
                key={resume.id}
                role="button"
                tabIndex={0}
                onClick={() => handleSelect(resume.id)}
                onKeyDown={(e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    handleSelect(resume.id);
                  }
                }}
                className={`group flex items-center justify-between p-3 rounded-xl border transition-all duration-200 cursor-pointer ${
                  isActive
                    ? 'border-accent/40 bg-accent/[0.10] shadow-[0_0_20px_rgba(94,106,210,0.15)]'
                    : 'border-white/[0.06] bg-[#09090c]/60 hover:border-white/15 hover:bg-white/[0.04]'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className={`p-2 rounded-lg transition-colors ${
                    isActive ? 'bg-accent/20 text-accent-bright' : 'bg-white/[0.04] text-foreground-muted group-hover:text-white'
                  }`}>
                    {isActive ? <CheckCircle2 size={16} /> : <FileText size={16} />}
                  </div>
                  <div className="min-w-0">
                    <p className={`text-xs font-semibold truncate ${isActive ? 'text-white' : 'text-foreground'}`}>
                      {resume.candidate_name || 'Unnamed candidate'}
                    </p>
                    <p className="text-[11px] text-foreground-subtle font-mono truncate">
                      {resume.filename} &bull; {formatDate(resume.created_at)}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0 ml-3">
                  {confirmDeleteId === resume.id ? (
                    <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        disabled={deletingId === resume.id}
                        onClick={(e) => handleDelete(resume.id, e)}
                        className="px-2 py-1 rounded-md text-[10px] font-mono bg-red-500/20 border border-red-500/40 text-red-300 hover:bg-red-500/30 disabled:opacity-50"
                      >
                        {deletingId === resume.id ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          'Confirm'
                        )}
                      </button>
                      <button
                        type="button"
                        disabled={deletingId === resume.id}
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteId(null);
                        }}
                        className="px-1.5 py-1 rounded-md text-[10px] font-mono text-foreground-muted hover:text-white"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={(e) => handleDelete(resume.id, e)}
                      className="p-1.5 rounded-lg text-foreground-subtle hover:text-red-400 hover:bg-red-500/10 transition-colors"
                      title="Delete resume"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                  <ChevronRight size={14} className={`transition-transform duration-200 ${
                    isActive ? 'text-accent translate-x-0.5' : 'text-foreground-subtle group-hover:translate-x-0.5'
                  }`} />
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Footer controls */}
      {resumes.length > 0 && (
        <div className="mt-4 pt-3 border-t border-white/[0.06] flex items-center justify-between">
          <button
            onClick={loadResumes}
            disabled={loading}
            className="btn-ghost text-xs text-foreground-muted hover:text-foreground"
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            <span>Sync Library</span>
          </button>
          <span className="text-[10px] font-mono text-foreground-subtle">
            {activeResumeId ? `Active: #${activeResumeId}` : 'None selected'}
          </span>
        </div>
      )}
    </SpotlightCard>
  );
}
