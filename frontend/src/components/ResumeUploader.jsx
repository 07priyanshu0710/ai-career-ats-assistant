import React, { useState } from 'react';
import { resumeApi } from '../api/client';
import { UploadCloud, FileText, AlertCircle, Loader2, FileCheck } from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

export default function ResumeUploader({ onResumeParsed, activeResumeId = null }) {
  const [dragActive, setDragActive] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [uploadedInfo, setUploadedInfo] = useState(null);

  const handleFile = async (file) => {
    if (!file) return;
    const ext = file.name.split('.').pop().toLowerCase();
    if (ext !== 'pdf' && ext !== 'docx') {
      setError('Only PDF (.pdf) and Word (.docx) files are supported.');
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setError('File exceeds the 10 MB maximum upload limit.');
      return;
    }

    setError('');
    setLoading(true);

    try {
      const parsedResume = await resumeApi.upload(file);
      setUploadedInfo({ id: parsedResume?.id, name: file.name });
      onResumeParsed(parsedResume);
    } catch (err) {
      setError(err.message || 'Failed to upload and parse resume');
    } finally {
      setLoading(false);
    }
  };

  return (
    <SpotlightCard className="p-6 md:p-7 flex flex-col h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 mb-5">
        <div>
          <div className="flex items-center gap-2.5 mb-1.5">
            <div className="p-2 rounded-lg bg-accent/10 border border-accent/20 text-accent">
              <UploadCloud size={18} />
            </div>
            <h2 className="text-lg font-semibold tracking-tight text-white">
              Resume Ingestion &amp; Parsing
            </h2>
          </div>
          <p className="text-xs text-foreground-muted">
            Upload a PDF or DOCX resume for text extraction, structured parsing, and vector indexing.
          </p>
        </div>
        <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-mono tracking-wider uppercase bg-white/[0.05] border border-white/10 text-foreground-subtle">
          RAG Pipeline
        </span>
      </div>

      {/* Drag & Drop Area */}
      <div
        className={`relative flex-1 flex flex-col items-center justify-center min-h-[190px] p-6 border-2 border-dashed rounded-xl transition-all duration-200 text-center select-none ${
          dragActive
            ? 'border-accent bg-accent/10 shadow-[0_0_30px_rgba(94,106,210,0.25)]'
            : 'border-white/10 bg-[#09090c]/50 hover:border-white/20 hover:bg-[#0c0c10]'
        } ${loading ? 'opacity-60 pointer-events-none' : ''}`}
      >
        <input
          type="file"
          id="resume-file-input"
          accept=".pdf,.docx"
          className="absolute inset-0 opacity-0 cursor-pointer w-full h-full z-10"
          onDragEnter={() => setDragActive(true)}
          onDragLeave={() => setDragActive(false)}
          onDrop={() => setDragActive(false)}
          onChange={(e) => {
            const selected = e.target.files?.[0];
            e.target.value = '';
            handleFile(selected);
          }}
          disabled={loading}
        />

        {loading ? (
          <div className="pointer-events-none flex flex-col items-center gap-3 py-4">
            <div className="relative">
              <div className="w-12 h-12 rounded-full border-2 border-accent/20 border-t-accent animate-spin" />
              <Loader2 className="absolute inset-0 m-auto text-accent animate-pulse" size={20} />
            </div>
            <div>
              <p className="text-sm font-medium text-white">Parsing candidate profile &amp; indexing...</p>
              <p className="text-xs text-foreground-muted mt-1">Extracting contact, skills, and work experience</p>
            </div>
          </div>
        ) : (
          <div className="pointer-events-none flex flex-col items-center gap-3">
            <div className="w-12 h-12 rounded-xl bg-white/[0.04] border border-white/10 flex items-center justify-center text-foreground-muted group-hover:text-accent group-hover:border-accent/30 transition-all duration-200">
              <FileText size={24} />
            </div>
            <div>
              <p className="text-sm font-medium text-foreground">
                Drop your resume file here, or <span className="text-accent hover:underline font-semibold">browse</span>
              </p>
              <p className="text-xs text-foreground-muted mt-1">
                Supports PDF or DOCX up to 10MB
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Notifications */}
      {error && (
        <div className="mt-4 flex items-center gap-2.5 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
          <AlertCircle size={16} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {uploadedInfo && uploadedInfo.id === activeResumeId && !loading && !error && (
        <div className="mt-4 flex items-center justify-between p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 text-xs">
          <div className="flex items-center gap-2">
            <FileCheck size={16} />
            <span>Active: <strong>{uploadedInfo.name}</strong></span>
          </div>
          <span className="font-mono text-[10px] text-emerald-400/80 uppercase">Parsed &amp; Ready</span>
        </div>
      )}
    </SpotlightCard>
  );
}
