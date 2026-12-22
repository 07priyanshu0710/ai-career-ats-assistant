import React, { useState } from 'react';
import { authApi, setAuthToken } from '../api/client';
import { User, Lock, ArrowRight, Sparkles, Loader2, AlertCircle } from 'lucide-react';
import AmbientBackground from './common/AmbientBackground';
import SpotlightCard from './common/SpotlightCard';

export default function AuthView({ onLoginSuccess, sessionExpired = false }) {
  const [isLogin, setIsLogin] = useState(true);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      if (!isLogin) {
        await authApi.register(email, password);
      }
      const res = await authApi.login(email, password);
      setAuthToken(res.access_token);
      onLoginSuccess(email);
    } catch (err) {
      setError(err.message || 'Authentication failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative min-h-screen flex flex-col justify-center items-center px-4 py-12">
      <AmbientBackground />

      <div className="w-full max-w-[440px] z-10">
        <SpotlightCard className="p-8 sm:p-10" spotlightSize={400}>
          {/* Header */}
          <div className="text-center mb-8">
            <div className="inline-flex items-center justify-center w-12 h-12 rounded-xl bg-accent/15 border border-accent/30 shadow-[0_0_24px_rgba(94,106,210,0.35)] mb-4">
              <Sparkles className="text-accent" size={24} />
            </div>
            <h1 className="text-2xl font-semibold tracking-tight text-gradient mb-1.5">
              AI Career &amp; ATS Assistant
            </h1>
            <p className="text-xs text-foreground-muted font-mono tracking-wider uppercase">
              Candidate Career &amp; ATS Platform
            </p>
          </div>

          {/* Segmented Mode Toggle */}
          <div className="flex p-1 rounded-xl bg-[#0c0c10] border border-white/[0.06] mb-6">
            <button
              type="button"
              onClick={() => { setIsLogin(true); setError(''); }}
              className={`flex-1 py-2 text-xs font-medium rounded-lg transition-all duration-200 ${
                isLogin
                  ? 'bg-surface-hover text-white shadow-sm border border-white/10 font-semibold'
                  : 'text-foreground-muted hover:text-white'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => { setIsLogin(false); setError(''); }}
              className={`flex-1 py-2 text-xs font-medium rounded-lg transition-all duration-200 ${
                !isLogin
                  ? 'bg-surface-hover text-white shadow-sm border border-white/10 font-semibold'
                  : 'text-foreground-muted hover:text-white'
              }`}
            >
              Create Account
            </button>
          </div>

          {/* Error Message */}
          {(error || sessionExpired) && (
            <div className="flex items-center gap-2.5 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs mb-6">
              <AlertCircle size={16} className="shrink-0" />
              <span>{error || 'Your session expired. Please sign in again.'}</span>
            </div>
          )}

          {/* Form */}
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="auth-email" className="block text-xs font-medium text-foreground-muted mb-1.5">
                Email Address
              </label>
              <div className="relative flex items-center">
                <User className="absolute left-3 text-foreground-muted" size={16} />
                <input
                  id="auth-email"
                  type="email"
                  required
                  placeholder="name@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="linear-input pl-10 text-sm"
                  autoComplete="email"
                />
              </div>
            </div>

            <div>
              <label htmlFor="auth-password" className="block text-xs font-medium text-foreground-muted mb-1.5 flex items-center justify-between">
                <span>Password</span>
                {!isLogin && (
                  <span className="text-[10px] font-mono text-foreground-subtle">6–72 characters</span>
                )}
              </label>
              <div className="relative flex items-center">
                <Lock className="absolute left-3 text-foreground-muted" size={16} />
                <input
                  id="auth-password"
                  type="password"
                  required
                  minLength={6}
                  maxLength={72}
                  placeholder="••••••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="linear-input pl-10 text-sm"
                  autoComplete={isLogin ? 'current-password' : 'new-password'}
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="btn-primary w-full py-2.5 mt-2 text-sm font-medium"
            >
              {loading ? (
                <>
                  <Loader2 className="animate-spin" size={18} />
                  <span>Authenticating...</span>
                </>
              ) : (
                <>
                  <span>{isLogin ? 'Sign In to Portal' : 'Create Account'}</span>
                  <ArrowRight size={16} />
                </>
              )}
            </button>
          </form>

          {/* Footer note */}
          <div className="mt-8 pt-6 border-t border-white/[0.06] text-center">
            <p className="text-[11px] text-foreground-subtle">
              Automated ATS Scoring &bull; STAR Bullet Optimizer &bull; Contextual AI Advisor
            </p>
          </div>
        </SpotlightCard>
      </div>
    </div>
  );
}
