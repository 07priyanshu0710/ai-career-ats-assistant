import React, { useState, useEffect, useCallback } from 'react';
import { applicationsApi, resumeApi } from '../api/client';
import {
  FileText,
  HelpCircle,
  Kanban,
  Loader2,
  Copy,
  Check,
  Plus,
  Trash2,
  AlertCircle,
  Sparkles,
} from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

const STATUSES = ['saved', 'applied', 'interviewing', 'offer', 'rejected'];

export default function CareerKitPanel({ resumeId, targetJD = '', onTargetJDChange }) {
  const [tab, setTab] = useState('cover');
  const [localJD, setLocalJD] = useState('');
  const jdText = targetJD !== undefined ? targetJD : localJD;
  const setJdText = onTargetJDChange || setLocalJD;

  // Cover letter state
  const [companyName, setCompanyName] = useState('');
  const [roleTitle, setRoleTitle] = useState('');
  const [tone, setTone] = useState('professional');
  const [coverLetter, setCoverLetter] = useState('');
  const [copiedCover, setCopiedCover] = useState(false);

  // Interview prep state
  const [questions, setQuestions] = useState([]);

  // Application tracker state
  const [apps, setApps] = useState([]);
  const [newCompany, setNewCompany] = useState('');
  const [newRole, setNewRole] = useState('');
  const [newStatus, setNewStatus] = useState('saved');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadApplications = useCallback(async () => {
    try {
      const list = await applicationsApi.list();
      setApps(Array.isArray(list) ? list : []);
    } catch {
      // Keep panel usable
    }
  }, []);

  useEffect(() => {
    loadApplications();
  }, [loadApplications]);

  const handleGenerateCoverLetter = async (e) => {
    e.preventDefault();
    if (!resumeId || !jdText.trim()) return;
    setLoading(true);
    setError('');
    try {
      const res = await resumeApi.coverLetter(resumeId, {
        job_description: jdText,
        company_name: companyName.trim() || null,
        role_title: roleTitle.trim() || null,
        tone,
      });
      setCoverLetter(res?.cover_letter || '');
    } catch (err) {
      setError(err.message || 'Failed to generate cover letter');
    } finally {
      setLoading(false);
    }
  };

  const handleGeneratePrep = async (e) => {
    e.preventDefault();
    if (!resumeId || !jdText.trim()) return;
    setLoading(true);
    setError('');
    try {
      const res = await resumeApi.interviewPrep(resumeId, jdText);
      setQuestions(Array.isArray(res?.questions) ? res.questions : []);
    } catch (err) {
      setError(err.message || 'Failed to generate interview prep');
    } finally {
      setLoading(false);
    }
  };

  const handleAddApplication = async (e) => {
    e.preventDefault();
    if (!newCompany.trim() || !newRole.trim()) return;
    setError('');
    try {
      const created = await applicationsApi.create({
        company: newCompany.trim(),
        role_title: newRole.trim(),
        status: newStatus,
        resume_id: resumeId || null,
      });
      setApps((prev) => [created, ...prev]);
      setNewCompany('');
      setNewRole('');
    } catch (err) {
      setError(err.message || 'Failed to save application');
    }
  };

  const handleStatusChange = async (appId, status) => {
    try {
      const updated = await applicationsApi.update(appId, { status });
      setApps((prev) => prev.map((a) => (a.id === appId ? updated : a)));
    } catch (err) {
      setError(err.message || 'Failed to update status');
    }
  };

  const handleDeleteApp = async (appId) => {
    try {
      await applicationsApi.remove(appId);
      setApps((prev) => prev.filter((a) => a.id !== appId));
    } catch (err) {
      setError(err.message || 'Failed to delete application');
    }
  };

  return (
    <SpotlightCard className="p-6 md:p-7 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-4">
        <div>
          <h2 className="text-lg font-semibold tracking-tight text-white">
            Application Career Kit
          </h2>
          <p className="text-xs text-foreground-muted">
            User-triggered cover letters, STAR interview prep, and lightweight application tracking.
          </p>
        </div>

        <div className="flex p-1 rounded-xl bg-[#0c0c10] border border-white/[0.08]">
          {[
            { id: 'cover', label: 'Cover Letter', icon: FileText },
            { id: 'prep', label: 'Interview Prep', icon: HelpCircle },
            { id: 'tracker', label: `Tracker (${apps.length})`, icon: Kanban },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => {
                setTab(id);
                setError('');
              }}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                tab === id
                  ? 'bg-accent/20 text-accent-bright border border-accent/30'
                  : 'text-foreground-muted hover:text-white'
              }`}
            >
              <Icon size={13} />
              <span>{label}</span>
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
          <AlertCircle size={15} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {tab === 'cover' && (
        <div className="space-y-4">
          <form onSubmit={handleGenerateCoverLetter} className="space-y-3">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <input
                type="text"
                maxLength={120}
                placeholder="Company Name (optional)"
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
                className="linear-input text-xs"
              />
              <input
                type="text"
                maxLength={120}
                placeholder="Role Title (optional)"
                value={roleTitle}
                onChange={(e) => setRoleTitle(e.target.value)}
                className="linear-input text-xs"
              />
              <select
                value={tone}
                onChange={(e) => setTone(e.target.value)}
                className="linear-input text-xs"
              >
                <option value="professional">Tone: Professional</option>
                <option value="enthusiastic">Tone: Enthusiastic</option>
                <option value="concise">Tone: Concise</option>
              </select>
            </div>
            <textarea
              rows={3}
              maxLength={10000}
              required
              placeholder="Target Job Description (synced with JD Match & Bullet Optimizer)..."
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
              className="linear-input text-xs"
            />
            <button
              type="submit"
              disabled={loading || !jdText.trim()}
              className="btn-primary text-xs py-2 px-4"
            >
              {loading ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
              <span>Generate Tailored Cover Letter</span>
            </button>
          </form>

          {coverLetter && (
            <div className="p-4 rounded-xl bg-[#09090d] border border-white/[0.06] space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-mono uppercase tracking-wider text-foreground-subtle">
                  Generated Cover Letter
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(coverLetter).catch(() => {});
                    setCopiedCover(true);
                    setTimeout(() => setCopiedCover(false), 2000);
                  }}
                  className="btn-ghost text-xs py-1 px-2"
                >
                  {copiedCover ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
                  <span>{copiedCover ? 'Copied' : 'Copy'}</span>
                </button>
              </div>
              <p className="text-xs text-foreground leading-relaxed whitespace-pre-line">{coverLetter}</p>
            </div>
          )}
        </div>
      )}

      {tab === 'prep' && (
        <div className="space-y-4">
          <form onSubmit={handleGeneratePrep} className="space-y-3">
            <textarea
              rows={3}
              maxLength={10000}
              required
              placeholder="Target Job Description for tailored technical & behavioral questions..."
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
              className="linear-input text-xs"
            />
            <button
              type="submit"
              disabled={loading || !jdText.trim()}
              className="btn-primary text-xs py-2 px-4"
            >
              {loading ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
              <span>Generate STAR Interview Prep</span>
            </button>
          </form>

          {questions.length > 0 && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {questions.map((q, idx) => (
                <div key={idx} className="p-4 rounded-xl bg-[#09090d] border border-white/[0.06] space-y-2">
                  <div className="flex items-center justify-between gap-2 text-[10px] font-mono">
                    <span className="px-2 py-0.5 rounded bg-accent/15 text-accent-bright border border-accent/25">
                      {q.category}
                    </span>
                    <span className="text-foreground-subtle">{q.focus_skill}</span>
                  </div>
                  <p className="text-xs font-semibold text-white">{q.question}</p>
                  <p className="text-[11px] text-foreground-muted leading-relaxed">{q.star_outline}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'tracker' && (
        <div className="space-y-4">
          <form onSubmit={handleAddApplication} className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
            <input
              type="text"
              required
              maxLength={200}
              placeholder="Company"
              value={newCompany}
              onChange={(e) => setNewCompany(e.target.value)}
              className="linear-input text-xs"
            />
            <input
              type="text"
              required
              maxLength={200}
              placeholder="Role Title"
              value={newRole}
              onChange={(e) => setNewRole(e.target.value)}
              className="linear-input text-xs"
            />
            <select
              value={newStatus}
              onChange={(e) => setNewStatus(e.target.value)}
              className="linear-input text-xs"
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s.charAt(0).toUpperCase() + s.slice(1)}
                </option>
              ))}
            </select>
            <button type="submit" className="btn-primary text-xs py-2 px-3">
              <Plus size={14} />
              <span>Track Role</span>
            </button>
          </form>

          {apps.length === 0 ? (
            <p className="text-xs text-foreground-muted">No applications tracked yet.</p>
          ) : (
            <div className="space-y-2 max-h-[260px] overflow-y-auto pr-1">
              {apps.map((item) => (
                <div
                  key={item.id}
                  className="p-3 rounded-xl bg-[#09090d] border border-white/[0.06] flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-white truncate">
                      {item.role_title} <span className="text-foreground-muted font-normal">@ {item.company}</span>
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      value={item.status}
                      onChange={(e) => handleStatusChange(item.id, e.target.value)}
                      className="linear-input text-[11px] py-1 px-2"
                    >
                      {STATUSES.map((s) => (
                        <option key={s} value={s}>
                          {s.charAt(0).toUpperCase() + s.slice(1)}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={() => handleDeleteApp(item.id)}
                      className="p-1.5 rounded-lg text-foreground-subtle hover:text-red-400 hover:bg-red-500/10"
                      title="Delete application"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </SpotlightCard>
  );
}
