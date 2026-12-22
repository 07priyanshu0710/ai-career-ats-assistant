import React, { useState } from 'react';
import { resumeApi, triggerBlobDownload } from '../api/client';
import {
  Briefcase,
  GraduationCap,
  FolderGit2,
  Award,
  Mail,
  Phone,
  MapPin,
  Linkedin,
  Github,
  Globe,
  Pencil,
  Save,
  X,
  Plus,
  Trash2,
  Loader2,
  AlertCircle,
  Download,
} from 'lucide-react';
import SpotlightCard from './common/SpotlightCard';

function normalizeProfile(raw) {
  const p = raw && typeof raw === 'object' ? raw : {};
  return {
    name: p.name || '',
    summary: p.summary || '',
    contact: {
      email: p.contact?.email || '',
      phone: p.contact?.phone || '',
      location: p.contact?.location || '',
      linkedin: p.contact?.linkedin || '',
      github: p.contact?.github || '',
      website: p.contact?.website || '',
    },
    skills: {
      hard_skills: Array.isArray(p.skills?.hard_skills) ? p.skills.hard_skills : [],
      soft_skills: Array.isArray(p.skills?.soft_skills) ? p.skills.soft_skills : [],
    },
    experience: Array.isArray(p.experience) ? p.experience : [],
    education: Array.isArray(p.education) ? p.education : [],
    projects: Array.isArray(p.projects) ? p.projects : [],
    certifications: Array.isArray(p.certifications) ? p.certifications : [],
  };
}

function splitCsv(text) {
  return Array.from(text.matchAll(/ *(?:"((?:[^"]|"")*)" *|([^,]*))(?:,|$)/g),
    ([, quoted, plain]) => quoted === undefined ? plain.trim() : quoted.replace(/""/g, '"')
  ).filter(Boolean);
}

function joinCsv(entries) {
  return entries.map((entry) =>
    /[",]/.test(entry) || entry !== entry.trim()
      ? `"${entry.replace(/"/g, '""')}"`
      : entry
  ).join(', ');
}

export default function ProfileEditorPanel({ resumeId, parsedProfile, onSaved, onClose }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(() => normalizeProfile(parsedProfile));
  const [hardSkillsText, setHardSkillsText] = useState(() =>
    joinCsv(normalizeProfile(parsedProfile).skills.hard_skills)
  );
  const [softSkillsText, setSoftSkillsText] = useState(() =>
    joinCsv(normalizeProfile(parsedProfile).skills.soft_skills)
  );
  const [certsText, setCertsText] = useState(() =>
    normalizeProfile(parsedProfile).certifications.join(', ')
  );
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState('');

  const handleExport = async () => {
    setExporting(true);
    setError('');
    try {
      const blob = await resumeApi.exportDocx(resumeId, []);
      triggerBlobDownload(blob, `resume-${resumeId}.docx`);
    } catch (err) {
      setError(err.message || 'Failed to export DOCX');
    } finally {
      setExporting(false);
    }
  };

  const profile = normalizeProfile(parsedProfile);

  const startEditing = () => {
    const fresh = normalizeProfile(parsedProfile);
    setDraft(fresh);
    setHardSkillsText(joinCsv(fresh.skills.hard_skills));
    setSoftSkillsText(joinCsv(fresh.skills.soft_skills));
    setCertsText(fresh.certifications.join(', '));
    setError('');
    setEditing(true);
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError('');

    const payload = {
      name: draft.name.trim() || null,
      summary: draft.summary.trim() || null,
      contact: {
        email: draft.contact.email.trim() || null,
        phone: draft.contact.phone.trim() || null,
        location: draft.contact.location.trim() || null,
        linkedin: draft.contact.linkedin.trim() || null,
        github: draft.contact.github.trim() || null,
        website: draft.contact.website.trim() || null,
      },
      skills: {
        hard_skills: splitCsv(hardSkillsText),
        soft_skills: splitCsv(softSkillsText),
      },
      experience: draft.experience.map((exp) => ({
        job_title: (exp.job_title || '').trim() || null,
        company: (exp.company || '').trim() || null,
        start_date: (exp.start_date || '').trim() || null,
        end_date: (exp.end_date || '').trim() || null,
        description: (exp.description || '').trim() || null,
      })),
      education: draft.education.map((edu) => ({
        degree: (edu.degree || '').trim() || null,
        major: (edu.major || '').trim() || null,
        institution: (edu.institution || '').trim() || null,
        graduation_year: edu.graduation_year ? Number(edu.graduation_year) || null : null,
      })),
      projects: draft.projects.map((proj) => ({
        name: (proj.name || '').trim() || null,
        description: (proj.description || '').trim() || null,
        technologies: Array.isArray(proj.technologies)
          ? proj.technologies
          : splitCsv(String(proj.technologies || '')),
        url: (proj.url || '').trim() || null,
      })),
      certifications: certsText.split(',').map((entry) => entry.trim()).filter(Boolean),
    };

    try {
      const updated = await resumeApi.update(resumeId, payload);
      setEditing(false);
      onSaved(updated);
    } catch (err) {
      setError(err.message || 'Failed to save profile changes');
    } finally {
      setSaving(false);
    }
  };

  const updateListField = (key, idx, field, value) => {
    setDraft((prev) => ({
      ...prev,
      [key]: prev[key].map((item, i) => (i === idx ? { ...item, [field]: value } : item)),
    }));
  };

  const removeListItem = (key, idx) => {
    setDraft((prev) => ({
      ...prev,
      [key]: prev[key].filter((_, i) => i !== idx),
    }));
  };

  const addListItem = (key, template) => {
    setDraft((prev) => ({
      ...prev,
      [key]: [...prev[key], template],
    }));
  };

  const contactItems = [
    { icon: Mail, label: 'Email', value: profile.contact.email },
    { icon: Phone, label: 'Phone', value: profile.contact.phone },
    { icon: MapPin, label: 'Location', value: profile.contact.location },
    { icon: Linkedin, label: 'LinkedIn', value: profile.contact.linkedin },
    { icon: Github, label: 'GitHub', value: profile.contact.github },
    { icon: Globe, label: 'Website', value: profile.contact.website },
  ].filter((item) => item.value);

  return (
    <SpotlightCard className="p-6 md:p-7 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-4">
        <div>
          <h3 className="text-base font-semibold text-white">Parsed Candidate Profile</h3>
          <p className="text-xs text-foreground-muted">
            Inspect extracted fields or fix gaps before running ATS, JD match, or RAG chat.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {!editing && (
            <button
              type="button"
              onClick={handleExport}
              disabled={exporting}
              className="btn-ghost text-xs py-1.5 px-2.5"
              title="Download single-column ATS DOCX"
            >
              {exporting ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
              <span>Export DOCX</span>
            </button>
          )}
          {!editing ? (
            <button type="button" onClick={startEditing} className="btn-secondary text-xs py-1.5 px-3">
              <Pencil size={13} />
              <span>Edit Profile</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setError('');
              }}
              className="btn-ghost text-xs py-1.5 px-3"
            >
              <X size={13} />
              <span>Cancel</span>
            </button>
          )}
          <button type="button" onClick={onClose} className="btn-ghost text-xs py-1.5 px-2.5">
            Close
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-xs">
          <AlertCircle size={15} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!editing ? (
        <div className="space-y-5 text-xs">
          {profile.summary && (
            <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06]">
              <p className="font-mono text-[10px] uppercase tracking-wider text-foreground-subtle mb-1">Summary</p>
              <p className="text-foreground leading-relaxed">{profile.summary}</p>
            </div>
          )}

          {contactItems.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {contactItems.map(({ icon: Icon, label, value }) => (
                <span
                  key={label}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/[0.03] border border-white/[0.07] text-foreground-muted"
                >
                  <Icon size={12} className="text-accent" />
                  <span className="truncate max-w-[240px]">{value}</span>
                </span>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06]">
              <p className="font-mono text-[10px] uppercase tracking-wider text-foreground-subtle mb-2">
                Hard Skills ({profile.skills.hard_skills.length})
              </p>
              <div className="flex flex-wrap gap-1.5">
                {profile.skills.hard_skills.length > 0 ? (
                  profile.skills.hard_skills.map((skill, idx) => (
                    <span key={idx} className="px-2 py-0.5 rounded bg-accent/10 border border-accent/25 text-accent-bright font-mono text-[11px]">
                      {skill}
                    </span>
                  ))
                ) : (
                  <span className="text-foreground-muted">None extracted</span>
                )}
              </div>
            </div>

            <div className="p-3.5 rounded-xl bg-white/[0.02] border border-white/[0.06]">
              <p className="font-mono text-[10px] uppercase tracking-wider text-foreground-subtle mb-2">
                Soft Skills ({profile.skills.soft_skills.length})
              </p>
              <div className="flex flex-wrap gap-1.5">
                {profile.skills.soft_skills.length > 0 ? (
                  profile.skills.soft_skills.map((skill, idx) => (
                    <span key={idx} className="px-2 py-0.5 rounded bg-white/[0.04] border border-white/[0.08] text-foreground-subtle font-mono text-[11px]">
                      {skill}
                    </span>
                  ))
                ) : (
                  <span className="text-foreground-muted">None extracted</span>
                )}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="p-4 rounded-xl bg-white/[0.02] border border-white/[0.06] space-y-2.5">
              <div className="flex items-center gap-2 text-white font-semibold">
                <Briefcase size={14} className="text-accent" />
                <span>Experience ({profile.experience.length})</span>
              </div>
              {profile.experience.length === 0 ? (
                <p className="text-foreground-muted">No experience entries extracted.</p>
              ) : (
                profile.experience.map((exp, idx) => (
                  <div key={idx} className="p-2.5 rounded-lg bg-[#0a0a0e] border border-white/[0.05]">
                    <p className="font-semibold text-white">
                      {exp.job_title || 'Role'} {exp.company ? `@ ${exp.company}` : ''}
                    </p>
                    {(exp.start_date || exp.end_date) && (
                      <p className="text-[11px] font-mono text-foreground-subtle">
                        {exp.start_date || '?'} — {exp.end_date || 'Present'}
                      </p>
                    )}
                    {exp.description && <p className="text-foreground-muted mt-1 leading-relaxed">{exp.description}</p>}
                  </div>
                ))
              )}
            </div>

            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-white/[0.02] border border-white/[0.06] space-y-2.5">
                <div className="flex items-center gap-2 text-white font-semibold">
                  <GraduationCap size={14} className="text-emerald-400" />
                  <span>Education ({profile.education.length})</span>
                </div>
                {profile.education.length === 0 ? (
                  <p className="text-foreground-muted">No education entries extracted.</p>
                ) : (
                  profile.education.map((edu, idx) => (
                    <div key={idx} className="p-2.5 rounded-lg bg-[#0a0a0e] border border-white/[0.05]">
                      <p className="font-semibold text-white">
                        {edu.degree || 'Degree'}
                        {edu.major ? ` in ${edu.major}` : ''}
                      </p>
                      <p className="text-foreground-muted">
                        {edu.institution || 'Institution'}
                        {edu.graduation_year ? ` (${edu.graduation_year})` : ''}
                      </p>
                    </div>
                  ))
                )}
              </div>

              <div className="p-4 rounded-xl bg-white/[0.02] border border-white/[0.06] space-y-2.5">
                <div className="flex items-center gap-2 text-white font-semibold">
                  <FolderGit2 size={14} className="text-indigo-400" />
                  <span>Projects ({profile.projects.length})</span>
                </div>
                {profile.projects.length === 0 ? (
                  <p className="text-foreground-muted">No projects extracted.</p>
                ) : (
                  profile.projects.map((proj, idx) => (
                    <div key={idx} className="p-2.5 rounded-lg bg-[#0a0a0e] border border-white/[0.05] space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <p className="font-semibold text-white">{proj.name || 'Project'}</p>
                        {proj.url && (
                          <span className="text-[11px] font-mono text-accent truncate max-w-[180px]">{proj.url}</span>
                        )}
                      </div>
                      {proj.description && <p className="text-foreground-muted">{proj.description}</p>}
                      {Array.isArray(proj.technologies) && proj.technologies.length > 0 && (
                        <div className="flex flex-wrap gap-1 pt-0.5">
                          {proj.technologies.map((tech, tIdx) => (
                            <span key={tIdx} className="px-1.5 py-0.5 rounded bg-white/[0.04] border border-white/[0.07] font-mono text-[10px] text-foreground-subtle">
                              {tech}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>

              {profile.certifications.length > 0 && (
                <div className="p-4 rounded-xl bg-white/[0.02] border border-white/[0.06]">
                  <div className="flex items-center gap-2 text-white font-semibold mb-1.5">
                    <Award size={14} className="text-amber-400" />
                    <span>Certifications</span>
                  </div>
                  <p className="text-foreground-muted">{profile.certifications.join(' • ')}</p>
                </div>
              )}
            </div>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSave} className="space-y-4 text-xs">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label className="block text-foreground-muted mb-1">Full Name</label>
              <input
                type="text"
                value={draft.name}
                onChange={(e) => setDraft((p) => ({ ...p, name: e.target.value }))}
                className="linear-input text-xs"
              />
            </div>
            {[
              ['email', 'Email'],
              ['phone', 'Phone'],
              ['location', 'Location'],
              ['linkedin', 'LinkedIn URL'],
            ].map(([field, label]) => (
              <div key={field}>
                <label className="block text-foreground-muted mb-1">{label}</label>
                <input
                  type="text"
                  value={draft.contact[field]}
                  onChange={(e) =>
                    setDraft((p) => ({ ...p, contact: { ...p.contact, [field]: e.target.value } }))
                  }
                  className="linear-input text-xs"
                />
              </div>
            ))}
            <div>
              <label className="block text-foreground-muted mb-1">GitHub / Website</label>
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  placeholder="GitHub URL"
                  value={draft.contact.github}
                  onChange={(e) => setDraft((p) => ({ ...p, contact: { ...p.contact, github: e.target.value } }))}
                  className="linear-input text-xs"
                />
                <input
                  type="text"
                  placeholder="Website URL"
                  value={draft.contact.website}
                  onChange={(e) => setDraft((p) => ({ ...p, contact: { ...p.contact, website: e.target.value } }))}
                  className="linear-input text-xs"
                />
              </div>
            </div>
          </div>

          <div>
            <label className="block text-foreground-muted mb-1">Professional Summary</label>
            <textarea
              rows={2}
              value={draft.summary}
              onChange={(e) => setDraft((p) => ({ ...p, summary: e.target.value }))}
              className="linear-input text-xs"
            />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-foreground-muted mb-1">Hard Skills (comma-separated)</label>
              <textarea
                rows={2}
                value={hardSkillsText}
                onChange={(e) => setHardSkillsText(e.target.value)}
                className="linear-input text-xs"
              />
            </div>
            <div>
              <label className="block text-foreground-muted mb-1">Soft Skills (comma-separated)</label>
              <textarea
                rows={2}
                value={softSkillsText}
                onChange={(e) => setSoftSkillsText(e.target.value)}
                className="linear-input text-xs"
              />
            </div>
            <div>
              <label className="block text-foreground-muted mb-1">Certifications (comma-separated)</label>
              <textarea
                rows={2}
                value={certsText}
                onChange={(e) => setCertsText(e.target.value)}
                className="linear-input text-xs"
              />
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-white">Experience</span>
              <button
                type="button"
                onClick={() =>
                  addListItem('experience', {
                    job_title: '',
                    company: '',
                    start_date: '',
                    end_date: '',
                    description: '',
                  })
                }
                className="inline-flex items-center gap-1 text-accent-bright hover:text-white font-mono text-[11px]"
              >
                <Plus size={12} />
                <span>Add Role</span>
              </button>
            </div>
            {draft.experience.map((exp, idx) => (
              <div key={idx} className="p-3 rounded-xl bg-white/[0.02] border border-white/[0.06] space-y-2">
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
                  <input
                    placeholder="Job Title"
                    value={exp.job_title || ''}
                    onChange={(e) => updateListField('experience', idx, 'job_title', e.target.value)}
                    className="linear-input text-xs"
                  />
                  <input
                    placeholder="Company"
                    value={exp.company || ''}
                    onChange={(e) => updateListField('experience', idx, 'company', e.target.value)}
                    className="linear-input text-xs"
                  />
                  <input
                    placeholder="Start (YYYY-MM)"
                    value={exp.start_date || ''}
                    onChange={(e) => updateListField('experience', idx, 'start_date', e.target.value)}
                    className="linear-input text-xs"
                  />
                  <div className="flex gap-1.5">
                    <input
                      placeholder="End (YYYY-MM)"
                      value={exp.end_date || ''}
                      onChange={(e) => updateListField('experience', idx, 'end_date', e.target.value)}
                      className="linear-input text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => removeListItem('experience', idx)}
                      className="p-2 rounded-lg text-foreground-muted hover:text-red-400"
                      title="Remove role"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
                <textarea
                  rows={2}
                  placeholder="Responsibilities and achievements"
                  value={exp.description || ''}
                  onChange={(e) => updateListField('experience', idx, 'description', e.target.value)}
                  className="linear-input text-xs"
                />
              </div>
            ))}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-white">Education</span>
              <button
                type="button"
                onClick={() =>
                  addListItem('education', { degree: '', major: '', institution: '', graduation_year: '' })
                }
                className="inline-flex items-center gap-1 text-accent-bright hover:text-white font-mono text-[11px]"
              >
                <Plus size={12} />
                <span>Add Education</span>
              </button>
            </div>
            {draft.education.map((edu, idx) => (
              <div key={idx} className="grid grid-cols-2 md:grid-cols-4 gap-2 p-3 rounded-xl bg-white/[0.02] border border-white/[0.06]">
                <input
                  placeholder="Degree"
                  value={edu.degree || ''}
                  onChange={(e) => updateListField('education', idx, 'degree', e.target.value)}
                  className="linear-input text-xs"
                />
                <input
                  placeholder="Major"
                  value={edu.major || ''}
                  onChange={(e) => updateListField('education', idx, 'major', e.target.value)}
                  className="linear-input text-xs"
                />
                <input
                  placeholder="Institution"
                  value={edu.institution || ''}
                  onChange={(e) => updateListField('education', idx, 'institution', e.target.value)}
                  className="linear-input text-xs"
                />
                <div className="flex gap-1.5">
                  <input
                    type="number"
                    placeholder="Year"
                    value={edu.graduation_year || ''}
                    onChange={(e) => updateListField('education', idx, 'graduation_year', e.target.value)}
                    className="linear-input text-xs"
                  />
                  <button
                    type="button"
                    onClick={() => removeListItem('education', idx)}
                    className="p-2 rounded-lg text-foreground-muted hover:text-red-400"
                    title="Remove education"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-white">Projects</span>
              <button
                type="button"
                onClick={() =>
                  addListItem('projects', { name: '', url: '', technologies: [], description: '' })
                }
                className="inline-flex items-center gap-1 text-accent-bright hover:text-white font-mono text-[11px]"
              >
                <Plus size={12} />
                <span>Add Project</span>
              </button>
            </div>
            {draft.projects.map((proj, idx) => (
              <div key={idx} className="p-3 rounded-xl bg-white/[0.02] border border-white/[0.06] space-y-2">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                  <input
                    placeholder="Project Name"
                    value={proj.name || ''}
                    onChange={(e) => updateListField('projects', idx, 'name', e.target.value)}
                    className="linear-input text-xs"
                  />
                  <input
                    placeholder="Repository or Live URL"
                    value={proj.url || ''}
                    onChange={(e) => updateListField('projects', idx, 'url', e.target.value)}
                    className="linear-input text-xs"
                  />
                  <div className="flex gap-1.5">
                    <input
                      placeholder="Technologies (comma-separated)"
                      value={
                        Array.isArray(proj.technologies)
                          ? joinCsv(proj.technologies)
                          : proj.technologies || ''
                      }
                      onChange={(e) => updateListField('projects', idx, 'technologies', e.target.value)}
                      className="linear-input text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => removeListItem('projects', idx)}
                      className="p-2 rounded-lg text-foreground-muted hover:text-red-400"
                      title="Remove project"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
                <textarea
                  rows={2}
                  placeholder="Project summary and outcomes"
                  value={proj.description || ''}
                  onChange={(e) => updateListField('projects', idx, 'description', e.target.value)}
                  className="linear-input text-xs"
                />
              </div>
            ))}
          </div>

          <div className="flex justify-end pt-2">
            <button type="submit" disabled={saving} className="btn-primary text-xs py-2 px-4">
              {saving ? (
                <>
                  <Loader2 className="animate-spin" size={14} />
                  <span>Saving &amp; Re-indexing...</span>
                </>
              ) : (
                <>
                  <Save size={14} />
                  <span>Save &amp; Re-index Profile</span>
                </>
              )}
            </button>
          </div>
        </form>
      )}
    </SpotlightCard>
  );
}
