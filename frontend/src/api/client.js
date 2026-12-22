// Same-origin is production-safe; the Vite dev server proxies /api locally.
const API_BASE = (import.meta.env.VITE_API_BASE || '/api/v1').replace(/\/$/, '');

export const getAuthToken = () => localStorage.getItem('token');
export const setAuthToken = (token) => localStorage.setItem('token', token);
export const removeAuthToken = () => localStorage.removeItem('token');

function formatErrorDetail(detail, fallback) {
  if (!detail) return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (typeof item === 'string' ? item : item?.msg || JSON.stringify(item)))
      .filter(Boolean);
    return messages.length > 0 ? messages.join('; ') : fallback;
  }
  if (typeof detail === 'object') {
    return detail.msg || detail.message || JSON.stringify(detail);
  }
  return String(detail);
}

export async function request(endpoint, options = {}) {
  const token = getAuthToken();
  const headers = {
    ...options.headers,
  };

  if (token && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  const response = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  if (response.status === 401 && endpoint !== '/auth/token' && token === getAuthToken()) {
    removeAuthToken();
    // Let the app react (e.g. return to the login view) instead of leaving
    // the user on a dashboard whose requests keep failing.
    window.dispatchEvent(new Event('auth:expired'));
  }

  if (response.status === 204) {
    return null;
  }

  const contentType = response.headers.get('content-type');
  let data = null;
  if (contentType && contentType.includes('application/json')) {
    const text = await response.text();
    data = text ? JSON.parse(text) : null;
  } else {
    data = await response.text();
  }

  if (!response.ok) {
    const rawMsg = formatErrorDetail(
      data?.detail ?? data?.message,
      `HTTP ${response.status} error`
    );

    // Log the full technical detail for developer debugging
    console.error(`[API ${response.status}] ${endpoint}:`, rawMsg);

    if (response.status === 404 && (rawMsg === 'Not Found' || rawMsg === 'Resume not found')) {
      throw new Error('The selected resume was not found. Please select or upload a resume.');
    }

    const isTechnical =
      /status \d{3}/i.test(rawMsg) ||
      /\{.*"error"/.test(rawMsg) ||
      /Traceback|Exception|RuntimeError/i.test(rawMsg) ||
      rawMsg.length > 200;

    const friendlyMsg = isTechnical
      ? 'Something went wrong. Please try again later.'
      : rawMsg;

    throw new Error(friendlyMsg);
  }

  return data;
}

export function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  // Defer revocation so Firefox/Safari finish reading the blob before cleanup.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}


export const authApi = {
  register: (email, password) =>
    request('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  login: (username, password) => {
    const formData = new URLSearchParams();
    formData.append('username', username);
    formData.append('password', password);
    return request('/auth/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: formData.toString(),
    });
  },
  me: () => request('/auth/me'),
  deleteAccount: () => request('/auth/me', { method: 'DELETE' }),
};

export const resumeApi = {
  upload: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return request('/resumes/upload', {
      method: 'POST',
      body: formData,
    });
  },
  list: () => request('/resumes'),
  get: (resumeId) => request(`/resumes/${resumeId}`),
  update: (resumeId, parsedProfile) =>
    request(`/resumes/${resumeId}`, {
      method: 'PATCH',
      body: JSON.stringify({ parsed_profile: parsedProfile }),
    }),
  remove: (resumeId) => request(`/resumes/${resumeId}`, {
    method: 'DELETE',
  }),
  getATSFeedback: (resumeId, force = false) =>
    request(`/resumes/${resumeId}/ats-feedback${force ? '?force=true' : ''}`, {
      method: 'POST',
    }),
  exportDocx: async (resumeId, tailoredBullets = []) => {
    const token = getAuthToken();
    const res = await fetch(`${API_BASE}/resumes/${resumeId}/export-docx`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ tailored_bullets: tailoredBullets }),
    });
    if (res.status === 401) {
      if (token === getAuthToken()) {
        removeAuthToken();
        window.dispatchEvent(new Event('auth:expired'));
      }
      throw new Error('Session expired. Please sign in again.');
    }
    if (!res.ok) {
      throw new Error('Failed to export DOCX resume');
    }
    return res.blob();
  },
  coverLetter: (resumeId, payload) =>
    request(`/resumes/${resumeId}/cover-letter`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  interviewPrep: (resumeId, jobDescription) =>
    request(`/resumes/${resumeId}/interview-prep`, {
      method: 'POST',
      body: JSON.stringify({ job_description: jobDescription }),
    }),
  matchJD: (resumeId, jobDescription) =>
    request(`/resumes/${resumeId}/match-jd`, {
      method: 'POST',
      body: JSON.stringify({ job_description: jobDescription }),
    }),
  matchJDs: (resumeId, jobDescriptions) =>
    request(`/resumes/${resumeId}/match-jds`, {
      method: 'POST',
      body: JSON.stringify({ job_descriptions: jobDescriptions }),
    }),
  matchHistory: (resumeId) => request(`/resumes/${resumeId}/match-history`),
  deleteMatchHistory: (resumeId, evaluationId) =>
    request(`/resumes/${resumeId}/match-history/${evaluationId}`, {
      method: 'DELETE',
    }),
  chat: (resumeId, query, history = []) =>
    request(`/resumes/${resumeId}/chat`, {
      method: 'POST',
      body: JSON.stringify({ query, history }),
    }),
  optimizeBullet: (resumeId, bulletPoint, targetJobDescription) =>
    request(`/resumes/${resumeId}/optimize-bullet`, {
      method: 'POST',
      body: JSON.stringify({
        bullet_point: bulletPoint,
        target_job_description: targetJobDescription || null,
      }),
    }),
  optimizeBullets: (resumeId, bulletPoints, targetJobDescription) =>
    request(`/resumes/${resumeId}/optimize-bullets`, {
      method: 'POST',
      body: JSON.stringify({
        bullet_points: bulletPoints,
        target_job_description: targetJobDescription || null,
      }),
    }),
};

export const applicationsApi = {
  list: () => request('/applications'),
  create: (payload) =>
    request('/applications', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  update: (id, payload) =>
    request(`/applications/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  remove: (id) =>
    request(`/applications/${id}`, {
      method: 'DELETE',
    }),
};
