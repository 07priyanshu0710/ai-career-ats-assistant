import React, { useState, useEffect, useRef } from 'react';
import AuthView from './components/AuthView';
import ResumeUploader from './components/ResumeUploader';
import ResumeList from './components/ResumeList';
import ATSFeedbackView from './components/ATSFeedbackView';
import JDMatchView from './components/JDMatchView';
import CareerChatView from './components/CareerChatView';
import BulletOptimizerView from './components/BulletOptimizerView';
import ProfileEditorPanel from './components/ProfileEditorPanel';
import CareerKitPanel from './components/CareerKitPanel';
import AmbientBackground from './components/common/AmbientBackground';
import SpotlightCard from './components/common/SpotlightCard';
import { authApi, getAuthToken, removeAuthToken, resumeApi } from './api/client';
import { Sparkles, LogOut, UserCheck, Shield, Zap, MessageSquare, Pencil, AlertTriangle, Trash2 } from 'lucide-react';

const ACTIVE_RESUME_KEY = 'active_resume_id';

function getCandidateInfo(activeResume) {
  if (!activeResume) return null;
  let profile = activeResume.parsed_profile || activeResume.parsed_data || activeResume;
  if (typeof profile === 'string') {
    try { profile = JSON.parse(profile); } catch { profile = {}; }
  }

  const name = profile.name || profile.candidate_name || profile.full_name || profile.contact?.name || 'Candidate';
  const skills = Array.isArray(profile.skills?.hard_skills)
    ? profile.skills.hard_skills
    : Array.isArray(profile.skills)
    ? profile.skills
    : Array.isArray(profile.hard_skills)
    ? profile.hard_skills
    : [];

  return { name, skills };
}

export default function App() {
  const [userEmail, setUserEmail] = useState('');
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [activeResume, setActiveResume] = useState(null);
  const [libraryRefreshKey, setLibraryRefreshKey] = useState(0);
  const [showProfilePanel, setShowProfilePanel] = useState(false);
  const [sharedTargetJD, setSharedTargetJD] = useState('');
  const [confirmDeleteAccount, setConfirmDeleteAccount] = useState(false);
  const [accountError, setAccountError] = useState('');
  const sessionGeneration = useRef(0);

  const selectActiveResume = (resumeObj) => {
    setActiveResume(resumeObj);
    if (resumeObj?.id) {
      localStorage.setItem(ACTIVE_RESUME_KEY, String(resumeObj.id));
    } else {
      localStorage.removeItem(ACTIVE_RESUME_KEY);
    }
  };

  useEffect(() => {
    const token = getAuthToken();
    if (!token) return;
    const generation = sessionGeneration.current;
    let cancelled = false;
    const isCurrentSession = () =>
      !cancelled && sessionGeneration.current === generation && getAuthToken() === token;

    setIsAuthenticated(true);
    authApi.me().then((me) => {
      if (isCurrentSession()) setUserEmail(me?.email || '');
    }).catch(() => {});
    const savedId = localStorage.getItem(ACTIVE_RESUME_KEY);
    if (savedId) {
      const isCurrentSelection = () =>
        isCurrentSession() && localStorage.getItem(ACTIVE_RESUME_KEY) === savedId;
      resumeApi.get(savedId).then((resume) => {
        if (isCurrentSelection()) setActiveResume(resume);
      }).catch(() => {
        if (isCurrentSelection()) localStorage.removeItem(ACTIVE_RESUME_KEY);
      });
    }
    return () => { cancelled = true; };
  }, []);

  // Expired/invalid session (401 from API) returns user to login view
  useEffect(() => {
    const onAuthExpired = () => {
      sessionGeneration.current += 1;
      setSharedTargetJD('');
      removeAuthToken();
      localStorage.removeItem(ACTIVE_RESUME_KEY);
      setIsAuthenticated(false);
      setSessionExpired(true);
      setActiveResume(null);
      setUserEmail('');
    };
    window.addEventListener('auth:expired', onAuthExpired);
    return () => {
      window.removeEventListener('auth:expired', onAuthExpired);
    };
  }, []);

  const handleLoginSuccess = (email) => {
    sessionGeneration.current += 1;
    setUserEmail(email);
    setSessionExpired(false);
    setIsAuthenticated(true);
  };

  const handleLogout = () => {
    sessionGeneration.current += 1;
    setSharedTargetJD('');
    removeAuthToken();
    localStorage.removeItem(ACTIVE_RESUME_KEY);
    setIsAuthenticated(false);
    setSessionExpired(false);
    setActiveResume(null);
    setUserEmail('');
    setConfirmDeleteAccount(false);
    setAccountError('');
  };

  const handleDeleteAccount = async () => {
    setAccountError('');
    try {
      await authApi.deleteAccount();
      handleLogout();
    } catch (err) {
      setConfirmDeleteAccount(false);
      setAccountError(err?.message || 'Failed to delete account. Please try again.');
    }
  };

  const handleResumeParsed = (parsedResume) => {
    selectActiveResume(parsedResume);
    setShowProfilePanel(false);
    setLibraryRefreshKey((prev) => prev + 1);
  };

  const handleProfileSaved = (updatedDetail) => {
    setActiveResume((current) => {
      if (current?.id !== updatedDetail.id) return current;
      return {
        ...updatedDetail,
        text_truncated: updatedDetail.text_truncated ?? current.text_truncated ?? false,
        atsRevision: (current.atsRevision ?? 0) + 1,
      };
    });
    setLibraryRefreshKey((prev) => prev + 1);
  };

  const handleResumeDeleted = (resumeId) => {
    if (activeResume?.id === resumeId) {
      selectActiveResume(null);
      setShowProfilePanel(false);
    }
  };

  const candidate = getCandidateInfo(activeResume);

  if (!isAuthenticated) {
    return <AuthView onLoginSuccess={handleLoginSuccess} sessionExpired={sessionExpired} />;
  }

  return (
    <div className="relative min-h-screen text-foreground antialiased selection:bg-accent/30 selection:text-white">
      <AmbientBackground />

      {/* Frosted Glass Navigation Bar */}
      <header className="sticky top-0 z-40 w-full border-b border-white/[0.06] bg-background-base/80 backdrop-blur-xl">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex items-center justify-center w-9 h-9 rounded-xl bg-accent/15 border border-accent/30 shadow-[0_0_16px_rgba(94,106,210,0.35)]">
              <Sparkles className="text-accent" size={18} />
            </div>
            <div>
              <span className="text-sm font-semibold tracking-tight text-white flex items-center gap-1.5">
                AI Career &amp; ATS Assistant
                <span className="px-1.5 py-0.2 rounded text-[10px] font-mono uppercase bg-white/[0.06] text-accent-bright border border-white/10">
                  v2.0
                </span>
              </span>
              <p className="hidden sm:block text-[11px] text-foreground-muted font-mono">
                Career Intelligence &amp; ATS Suite
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {userEmail && (
              <div className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg bg-white/[0.04] border border-white/[0.08] text-xs font-mono text-foreground-muted">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                <span>{userEmail}</span>
              </div>
            )}
            {confirmDeleteAccount ? (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={handleDeleteAccount}
                  className="btn-secondary text-[11px] py-1 px-2 text-red-400 border-red-500/40"
                >
                  Confirm Delete
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDeleteAccount(false)}
                  className="btn-ghost text-[11px] py-1 px-2"
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmDeleteAccount(true)}
                className="btn-ghost text-xs py-1.5 px-2 hover:text-red-400"
                title="Delete account and all resumes"
              >
                <Trash2 size={13} />
              </button>
            )}
            <button
              onClick={handleLogout}
              className="btn-secondary text-xs py-1.5 px-3 hover:text-red-400 hover:border-red-500/30"
              title="Sign out"
            >
              <LogOut size={14} />
              <span>Logout</span>
            </button>
          </div>
        </div>
      </header>

      {/* Main Container */}
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
        {accountError && (
          <div className="flex items-center justify-between gap-3 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
            <span className="flex items-center gap-2">
              <AlertTriangle size={14} className="shrink-0" />
              <span>{accountError}</span>
            </span>
            <button
              type="button"
              onClick={() => setAccountError('')}
              className="btn-ghost text-[11px] py-0.5 px-2"
            >
              Dismiss
            </button>
          </div>
        )}
        {/* Ingestion & Library Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
          <div className="lg:col-span-7">
            <ResumeUploader onResumeParsed={handleResumeParsed} activeResumeId={activeResume?.id || null} />
          </div>
          <div className="lg:col-span-5">
            <ResumeList
              activeResumeId={activeResume?.id}
              refreshKey={libraryRefreshKey}
              onSelect={selectActiveResume}
              onDelete={handleResumeDeleted}
            />
          </div>
        </div>

        {/* Active Candidate Profile Banner */}
        {candidate && (
          <SpotlightCard className="p-6">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div className="flex items-start gap-3.5">
                <div className="p-2.5 rounded-xl bg-accent/15 border border-accent/25 text-accent shrink-0">
                  <UserCheck size={22} />
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h2 className="text-lg font-semibold tracking-tight text-white">
                      {candidate.name}
                    </h2>
                    <span className="px-2 py-0.5 rounded-md text-[11px] font-mono bg-accent/10 border border-accent/30 text-accent-bright">
                      Resume #{activeResume.id}
                    </span>
                    <span className="px-2 py-0.5 rounded-md text-[11px] font-mono bg-emerald-500/10 border border-emerald-500/20 text-emerald-400">
                      Context Loaded
                    </span>
                  </div>
                  <p className="text-xs text-foreground-muted mt-1">
                    Candidate profile parsed, indexed, and ready for evidence-based analysis.
                  </p>
                  {activeResume?.text_truncated && (
                    <p className="text-[11px] text-amber-400 mt-1 flex items-center gap-1.5">
                      <AlertTriangle size={12} />
                      <span>Resume exceeded 16,000 characters during AI extraction — verify lower-page details in Profile Editor.</span>
                    </p>
                  )}
                </div>
              </div>

              <div className="flex flex-col items-start md:items-end gap-2">
                {candidate.skills.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 max-w-xl md:justify-end">
                    {candidate.skills.slice(0, 8).map((skill, index) => (
                      <span
                        key={index}
                        className="px-2.5 py-1 rounded-md text-[11px] font-mono bg-white/[0.04] border border-white/[0.08] text-foreground-subtle hover:text-white transition-colors"
                      >
                        {skill}
                      </span>
                    ))}
                    {candidate.skills.length > 8 && (
                      <span className="px-2 py-1 rounded-md text-[11px] font-mono bg-white/[0.02] border border-white/[0.05] text-foreground-muted">
                        +{candidate.skills.length - 8} more
                      </span>
                    )}
                  </div>
                )}
                <button
                  type="button"
                  onClick={() => setShowProfilePanel((prev) => !prev)}
                  className="btn-secondary text-xs py-1.5 px-3"
                >
                  <Pencil size={12} />
                  <span>{showProfilePanel ? 'Hide Profile Editor' : 'Inspect / Edit Profile'}</span>
                </button>
              </div>
            </div>
          </SpotlightCard>
        )}

        {activeResume && showProfilePanel && (
          <ProfileEditorPanel
            key={`profile-${activeResume.id}`}
            resumeId={activeResume.id}
            parsedProfile={activeResume.parsed_profile || activeResume.parsed_data}
            onSaved={handleProfileSaved}
            onClose={() => setShowProfilePanel(false)}
          />
        )}

        {/* Intelligence Suites */}
        {activeResume ? (
          <div className="space-y-6">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
              <div className="lg:col-span-6">
                <ATSFeedbackView
                  key={`ats-${activeResume.id}-${activeResume.atsRevision ?? 0}`}
                  resumeId={activeResume.id}
                  initialFeedback={activeResume.ats_feedback || null}
                />
              </div>
              <div className="lg:col-span-6">
                <JDMatchView
                  key={`jd-${activeResume.id}`}
                  resumeId={activeResume.id}
                  targetJD={sharedTargetJD}
                  onTargetJDChange={setSharedTargetJD}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
              <div className="lg:col-span-7">
                <BulletOptimizerView
                  key={`optimizer-${activeResume.id}`}
                  resumeId={activeResume.id}
                  parsedProfile={activeResume.parsed_profile || activeResume.parsed_data}
                  sharedTargetJD={sharedTargetJD}
                  onTargetJDChange={setSharedTargetJD}
                />
              </div>
              <div className="lg:col-span-5">
                <CareerChatView key={`chat-${activeResume.id}`} resumeId={activeResume.id} />
              </div>
            </div>

            <CareerKitPanel
              key={`kit-${activeResume.id}`}
              resumeId={activeResume.id}
              targetJD={sharedTargetJD}
              onTargetJDChange={setSharedTargetJD}
            />
          </div>
        ) : (
          <SpotlightCard className="p-8 sm:p-12 text-center">
            <div className="max-w-xl mx-auto">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-accent/15 border border-accent/25 text-accent shadow-[0_0_24px_rgba(94,106,210,0.3)] mb-5">
                <Sparkles size={28} />
              </div>
              <h2 className="text-xl sm:text-2xl font-semibold tracking-tight text-white mb-2">
                Career Intelligence &amp; ATS Platform
              </h2>
              <p className="text-xs sm:text-sm text-foreground-muted leading-relaxed mb-8">
                Upload or select a resume to run ATS analysis, STAR-formatted bullet rewriting, job-description matching, and grounded Q&amp;A.
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-left">
                <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06]">
                  <div className="flex items-center gap-2 mb-1.5 text-emerald-400">
                    <Shield size={16} />
                    <span className="text-xs font-semibold text-white">ATS Analysis</span>
                  </div>
                  <p className="text-[11px] text-foreground-muted">
                    Automated layout, skill density, and completeness scans.
                  </p>
                </div>

                <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06]">
                  <div className="flex items-center gap-2 mb-1.5 text-accent-bright">
                    <Zap size={16} />
                    <span className="text-xs font-semibold text-white">STAR Optimizer</span>
                  </div>
                  <p className="text-[11px] text-foreground-muted">
                    Creates impact-focused versions without inventing metrics.
                  </p>
                </div>

                <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06]">
                  <div className="flex items-center gap-2 mb-1.5 text-indigo-400">
                    <MessageSquare size={16} />
                    <span className="text-xs font-semibold text-white">RAG Advisor</span>
                  </div>
                  <p className="text-[11px] text-foreground-muted">
                    Grounded AI chat answers for strengths &amp; interviews.
                  </p>
                </div>
              </div>
            </div>
          </SpotlightCard>
        )}
      </main>
    </div>
  );
}
