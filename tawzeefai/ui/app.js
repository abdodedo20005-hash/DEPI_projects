/* TawzeefAI web UI: one small vanilla-JS app, no framework, no build step.
   Talks to the FastAPI JSON API with a bearer token kept in localStorage. */

const API = '';
const TOKEN_KEY = 'tawzeef.token';
const USER_KEY = 'tawzeef.user';
let supabase = null;

const state = {
  token: localStorage.getItem(TOKEN_KEY) || '',
  user: JSON.parse(localStorage.getItem(USER_KEY) || 'null'),
  view: '',
  cache: {},
  modal: null,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

function initials(name) {
  const parts = String(name || '?').trim().split(/\s+/).slice(0, 2);
  return parts.map((p) => p[0] ? p[0].toUpperCase() : '').join('') || '?';
}

function fmtDate(value, withTime = false) {
  if (!value) return '-';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return esc(value);
  const opts = withTime
    ? { year: 'numeric', month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' }
    : { year: 'numeric', month: 'short', day: '2-digit' };
  return d.toLocaleString(undefined, opts);
}

function fmtDay(value) {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return esc(value);
  return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

function fmtTime(value) {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
}

function pct(value) {
  const n = Number(value || 0);
  return `${Math.round(n * 100)}%`;
}

function label(value) {
  return String(value || '').replace(/_/g, ' ');
}

/* ------------------------------------------------------------------ API */
class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : JSON.stringify(detail));
    this.status = status;
    this.detail = detail;
  }
}

async function api(path, { method = 'GET', body, form, files, quiet = false } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let payload;
  if (form) {
    payload = new URLSearchParams(form);
    headers['Content-Type'] = 'application/x-www-form-urlencoded';
  } else if (files) {
    payload = files;
  } else if (body !== undefined) {
    payload = JSON.stringify(body);
    headers['Content-Type'] = 'application/json';
  }
  const res = await fetch(`${API}${path}`, { method, headers, body: payload });
  if (res.status === 401 && state.token) {
    signOut(true);
    throw new ApiError(401, 'Session expired, please sign in again.');
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    let detail = data && data.detail !== undefined ? data.detail : (data || res.statusText);
    if (detail && typeof detail === 'object' && detail.message) detail = detail.message;
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg || JSON.stringify(d)).join('; ');
    if (!quiet) toast(String(detail || `Request failed (${res.status})`), 'err');
    throw new ApiError(res.status, detail);
  }
  return data;
}

/* ------------------------------------------------------------------ toasts */
function toast(message, kind = 'info', ms = 4200) {
  const host = $('#toasts');
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = `<svg class="ico"><use href="#${kind === 'ok' ? 'i-check' : kind === 'err' ? 'i-alert' : 'i-clock'}"/></svg><div>${esc(message)}</div>`;
  host.appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateY(4px)'; }, ms - 220);
  setTimeout(() => el.remove(), ms);
}

/* ------------------------------------------------------------------ modal */
function openModal({ title, subtitle = '', body = '', footer = '', wide = false, onMount }) {
  const root = $('#modal-root');
  root.innerHTML = `
    <div class="modal-backdrop" id="modal-backdrop">
      <div class="modal" role="dialog" aria-modal="true" style="${wide ? 'width:min(1040px,100%)' : ''}">
        <div class="modal-head">
          <div class="stack">
            <h3>${esc(title)}</h3>
            ${subtitle ? `<p class="muted small">${esc(subtitle)}</p>` : ''}
          </div>
          <button class="icon-btn" id="modal-close" aria-label="Close"><svg class="ico"><use href="#i-x"/></svg></button>
        </div>
        <div class="modal-body">${body}</div>
        ${footer ? `<div class="modal-foot">${footer}</div>` : ''}
      </div>
    </div>`;
  const close = () => { root.innerHTML = ''; state.modal = null; };
  $('#modal-close').onclick = close;
  $('#modal-backdrop').addEventListener('mousedown', (event) => { if (event.target.id === 'modal-backdrop') close(); });
  document.addEventListener('keydown', function onKey(event) {
    if (event.key === 'Escape') { close(); document.removeEventListener('keydown', onKey); }
  });
  state.modal = { close };
  if (onMount) onMount(root, close);
  return close;
}

/* ------------------------------------------------------------------ auth */
function saveSession(token, user) {
  state.token = token;
  state.user = user;
  if (!supabase) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  }
}

function clearSession() {
  state.token = '';
  state.user = null;
  state.cache = {};
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  $('#shell').classList.add('hidden');
  $('#login').classList.remove('hidden');
}

async function signOut(silent = false) {
  clearSession();
  setAuthMode('login');
  if (supabase) {
    const { error } = await supabase.auth.signOut(silent ? { scope: 'local' } : {});
    if (error && !silent) { toast(error.message, 'err'); return; }
  }
  if (!silent) toast('Signed out.');
}

const DEMO = [
  ['hr@tawzeef.example.com', 'HR'],
  ['admin@tawzeef.example.com', 'Admin'],
  ['employee@tawzeef.example.com', 'Employee'],
  ['candidate1@tawzeef.example.com', 'Candidate'],
];

let authMode = 'login';

function setAuthMode(mode) {
  authMode = mode;
  const isRegister = mode === 'register';
  const recovering = mode === 'recovery';
  $('#auth-title').textContent = recovering ? 'Set a new password' : (isRegister ? 'Create your candidate account' : 'Sign in');
  $('#auth-sub').textContent = isRegister
    ? 'Candidates can register here. HR and admin accounts are created by an admin.'
    : (recovering ? 'Enter a new password for your account.' :
      (supabase ? 'Use your TawzeefAI account.' : 'Use a demo account or your own candidate account.'));
  $('#login-email-field').classList.toggle('hidden', recovering);
  $('#login-email').required = !recovering;
  $('#login-name-field').classList.toggle('hidden', !isRegister);
  $('#login-name').required = isRegister;
  $('#login-password').autocomplete = (isRegister || recovering) ? 'new-password' : 'current-password';
  $('#login-submit').textContent = recovering ? 'Save password' : (isRegister ? 'Create account' : 'Sign in');
  $('#auth-switch-text').textContent = isRegister ? 'Already registered?' : 'New here?';
  $('#auth-switch').textContent = isRegister ? 'Sign in instead' : 'Create a candidate account';
  $('#demo-accounts').classList.toggle('hidden', isRegister || !!supabase);
  $('#auth-controls').classList.toggle('hidden', recovering);
  $('#password-reset').classList.toggle('hidden', !supabase || mode !== 'login');
  $('#login-error').classList.add('hidden');
}

async function submitAuth(event) {
  event.preventDefault();
  const email = $('#login-email').value.trim();
  const password = $('#login-password').value;
  const error = $('#login-error');
  error.classList.add('hidden');
  const button = $('#login-submit');
  button.disabled = true;
  try {
    if (supabase) {
      if (authMode === 'recovery') {
        const { error } = await supabase.auth.updateUser({ password });
        if (error) throw error;
        await signOut(true);
        toast('Password updated. Sign in with your new password.', 'ok');
        return;
      }
      const result = authMode === 'register'
        ? await supabase.auth.signUp({ email, password, options: {
          data: { full_name: $('#login-name').value.trim() },
          emailRedirectTo: location.origin + '/',
        } })
        : await supabase.auth.signInWithPassword({ email, password });
      if (result.error) throw result.error;
      if (!result.data.session) {
        setAuthMode('login');
        toast('Check your email to confirm your account.', 'ok');
        return;
      }
      saveSession(result.data.session.access_token, null);
      await bootApp();
      return;
    }
    if (authMode === 'register') {
      await api('/auth/register', { method: 'POST', body: { email, password, full_name: $('#login-name').value.trim() } });
      toast('Account created. Signing you in.', 'ok');
    }
    const data = await api('/auth/login', { method: 'POST', form: { username: email, password } });
    saveSession(data.access_token, data.user);
    await bootApp();
  } catch (err) {
    error.textContent = String(err.detail || err.message || 'Could not sign in.');
    error.classList.remove('hidden');
  } finally {
    button.disabled = false;
  }
}

/* ------------------------------------------------------------------ navigation */
const NAV = {
  candidate: [
    { view: 'applications', label: 'My applications', icon: 'i-file' },
    { view: 'jobs', label: 'Ask about a job', icon: 'i-chat' },
  ],
  employee: [
    { view: 'policy', label: 'HR policy Q&A', icon: 'i-book' },
  ],
  hr: [
    { view: 'dashboard', label: 'Dashboard', icon: 'i-chart' },
    { view: 'ranking', label: 'Ranking', icon: 'i-rank' },
    { view: 'calendar', label: 'Interviews', icon: 'i-calendar' },
    { view: 'audit', label: 'Audit log', icon: 'i-shield' },
  ],
  admin: [
    { view: 'dashboard', label: 'Dashboard', icon: 'i-chart' },
    { view: 'ranking', label: 'Ranking', icon: 'i-rank' },
    { view: 'calendar', label: 'Interviews', icon: 'i-calendar' },
    { view: 'audit', label: 'Audit log', icon: 'i-shield' },
    { view: 'users', label: 'Users', icon: 'i-users' },
    { view: 'system', label: 'System', icon: 'i-settings' },
  ],
};

const TITLES = {
  applications: ['My applications', 'Apply, upload your CV and follow every step of your application.'],
  cvs: ['CVs', 'View and download private CVs.'],
  jobs: ['Ask about a job', 'Ask what a role needs. Answers come from the job descriptions only.'],
  policy: ['HR policy Q&A', 'Ask about leave, pay, remote work and more. Every answer cites the handbook page.'],
  dashboard: ['Dashboard', 'Screening funnel, volume and time to interview, straight from the database.'],
  ranking: ['Ranking', 'Ranked candidates with the score breakdown and the evidence behind every point.'],
  calendar: ['Interviews', 'Open slots and booked interviews.'],
  audit: ['Audit log', 'Every decision and every denied access, newest first.'],
  users: ['Users', 'Accounts and roles.'],
  system: ['System', 'Search index, evaluation results and configuration health.'],
};

function navItems(role) {
  const items = NAV[role] || [];
  if (!supabase || !['candidate', 'hr', 'admin'].includes(role)) return items;
  return [...items, { view: 'cvs', label: role === 'candidate' ? 'My CVs' : 'CVs', icon: 'i-file' }];
}

function renderNav() {
  const items = navItems(state.user.role);
  const nav = $('#nav');
  nav.innerHTML = `<div class="nav-label">Workspace</div>` + items.map((item) => `
    <button class="nav-item ${item.view === state.view ? 'active' : ''}" data-view="${item.view}">
      <svg class="ico"><use href="#${item.icon}"/></svg><span>${esc(item.label)}</span>
    </button>`).join('');
  $$('.nav-item', nav).forEach((btn) => { btn.onclick = () => go(btn.dataset.view); });
  $('#user-chip').innerHTML = `
    <div class="avatar">${esc(initials(state.user.full_name || state.user.email))}</div>
    <div><strong>${esc(state.user.full_name || state.user.email)}</strong><small>${esc(state.user.role)}</small></div>`;
}

function setHeader(title, sub, actionsHtml = '') {
  $('#page-title').textContent = title;
  $('#page-sub').textContent = sub || '';
  $('#page-actions').innerHTML = actionsHtml;
}

function go(view) {
  state.view = view;
  if (location.hash.slice(1) !== view) history.replaceState(null, '', `#${view}`);
  renderNav();
  const [title, sub] = TITLES[view] || ['TawzeefAI', ''];
  setHeader(title, sub);
  const host = $('#view');
  host.innerHTML = skeletonView();
  const renderer = VIEWS[view];
  if (!renderer) { host.innerHTML = emptyState('Nothing here yet.'); return; }
  renderer(host).catch((err) => {
    if (err instanceof ApiError && err.status === 401) return;
    host.innerHTML = `<div class="card card-pad"><div class="notfound"><svg class="ico"><use href="#i-alert"/></svg><div><strong>Could not load this page.</strong><div class="small">${esc(err.detail || err.message)}</div></div></div></div>`;
  });
}

/* ------------------------------------------------------------------ shared bits */
function skeletonView() {
  return `<div class="grid kpi">${'<div class="card kpi-tile"><div class="skeleton" style="width:60%"></div><div class="skeleton" style="width:40%;height:26px"></div></div>'.repeat(4)}</div>
    <div class="card card-pad"><div class="skeleton" style="width:35%;margin-bottom:14px"></div>${'<div class="skeleton" style="margin-bottom:9px"></div>'.repeat(6)}</div>`;
}

function emptyState(text, actionHtml = '', icon = 'i-file') {
  return `<div class="empty"><svg class="ico"><use href="#${icon}"/></svg><strong>${esc(text)}</strong>${actionHtml}</div>`;
}

function statusBadge(status) {
  const s = String(status || '');
  return `<span class="badge ${esc(s)}">${esc(label(s))}</span>`;
}

function scoreCell(total, threshold = 60) {
  const value = Number(total || 0);
  const cls = value < threshold ? 'low' : '';
  return `<div class="score"><div class="score-track"><div class="score-fill ${cls}" style="width:${Math.max(2, Math.min(100, value))}%"></div></div><span class="score-val">${value.toFixed(1)}</span></div>`;
}

function chips(list, cls = '') {
  if (!list || !list.length) return '<span class="muted small">-</span>';
  return `<div class="chips">${list.map((item) => `<span class="chip static ${cls}">${esc(item)}</span>`).join('')}</div>`;
}

function flagBadges(flags) {
  if (!flags || !flags.length) return '<span class="muted small">-</span>';
  return `<div class="chips">${flags.map((flag) => `<span class="badge flag">${esc(label(flag))}</span>`).join('')}</div>`;
}

function copy(text) {
  if (navigator.clipboard) navigator.clipboard.writeText(text).then(() => toast('Copied.', 'ok'));
}

/* ------------------------------------------------------------------ boot */
async function bootApp() {
  if (!state.token) { $('#login').classList.remove('hidden'); $('#shell').classList.add('hidden'); return; }
  let user = state.user;
  try {
    user = await api('/auth/me', { quiet: true });
    state.user = user;
    if (!supabase) localStorage.setItem(USER_KEY, JSON.stringify(user));
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return;
    $('#login-error').textContent = 'Could not load your TawzeefAI profile. Please try again.';
    $('#login-error').classList.remove('hidden');
    return;
  }
  $('#login').classList.add('hidden');
  $('#shell').classList.remove('hidden');
  renderNav();
  const views = navItems(user.role).map((item) => item.view);
  const wanted = location.hash.slice(1);
  go(views.includes(wanted) ? wanted : views[0]);
}

function initLogin() {
  $('#login-form').addEventListener('submit', submitAuth);
  $('#auth-switch').onclick = () => setAuthMode(authMode === 'login' ? 'register' : 'login');
  $('#demo-chips').innerHTML = DEMO.map(([email, name]) =>
    `<button type="button" class="chip" data-email="${esc(email)}">${esc(name)}</button>`).join('');
  $$('#demo-chips .chip').forEach((chip) => {
    chip.onclick = () => { $('#login-email').value = chip.dataset.email; $('#login-password').focus(); };
  });
  $('#logout').onclick = () => signOut();
  $('#password-reset').onclick = async () => {
    const email = $('#login-email');
    if (!email.reportValidity()) return;
    const { error } = await supabase.auth.resetPasswordForEmail(email.value.trim(), {
      redirectTo: location.origin + '/',
    });
    toast(error ? error.message : 'Check your email for the password reset link.', error ? 'err' : 'ok');
  };
  setAuthMode('login');
}

document.addEventListener('DOMContentLoaded', async () => {
  $('#login-submit').disabled = true;
  try {
    const config = await api('/auth/config');
    if (config.provider === 'supabase') {
      clearSession();
      const { createClient } = await import('https://esm.sh/@supabase/supabase-js@2.120.0');
      supabase = createClient(config.url, config.publishable_key);
      supabase.auth.onAuthStateChange((event, session) => {
        state.token = session?.access_token || '';
        if (event === 'PASSWORD_RECOVERY') {
          $('#shell').classList.add('hidden');
          $('#login').classList.remove('hidden');
          setAuthMode('recovery');
        } else if (event === 'SIGNED_OUT') {
          clearSession();
        } else if (session && (event === 'INITIAL_SESSION' || event === 'SIGNED_IN') &&
                   authMode !== 'recovery' && !state.user) {
          setTimeout(bootApp, 0);
        }
      });
    }
    initLogin();
    if (!supabase) await bootApp();
    $('#login-submit').disabled = false;
  } catch {
    $('#login-error').textContent = 'Could not load the authentication service. Refresh to retry.';
    $('#login-error').classList.remove('hidden');
  }
});

async function viewCVs(host) {
  const role = state.user.role;
  const base = role === 'candidate' ? '/candidate/cvs' : (role === 'admin' ? '/admin/cvs' : '/hr/cvs');
  const detailBase = role === 'candidate' ? base : '/hr/cvs';
  const files = await api(base);
  const upload = role === 'candidate'
    ? '<form id="cv-library-upload" class="card card-pad"><label class="field"><span>New CV (PDF or DOCX)</span><input type="file" name="file" accept=".pdf,.docx" required></label><button type="submit" class="btn primary">Upload CV</button></form>'
    : '';
  const rows = files.map((file) => `
    <tr>
      <td>${esc(file.file_name)}</td><td>${fmtDate(file.created_at)}</td>
      <td>${Math.ceil(file.file_size / 1024)} KB</td>
      <td><button type="button" class="btn" data-cv-download="${esc(file.id)}">Download</button>
      ${(['admin', 'candidate'].includes(role) && file.application_id === null)
        ? `<button type="button" class="btn" data-cv-delete="${esc(file.id)}">Delete</button>` : ''}</td>
    </tr>`).join('');
  host.innerHTML = upload + (rows
    ? `<div class="card"><table><thead><tr><th>CV</th><th>Uploaded</th><th>Size</th><th>Actions</th></tr></thead><tbody>${rows}</tbody></table></div>`
    : `<div class="card">${emptyState('No CVs yet.')}</div>`);
  const form = $('#cv-library-upload');
  if (form) form.onsubmit = async (event) => {
    event.preventDefault();
    const button = $('button[type="submit"]', form);
    button.disabled = true;
    try {
      await api(base, { method: 'POST', files: new FormData(form) });
      go('cvs');
    } catch { button.disabled = false; }
  };
  $$('[data-cv-download]', host).forEach((button) => {
    button.onclick = async () => {
      try {
        const { download_url: url } = await api(`${detailBase}/${button.dataset.cvDownload}`);
        const link = document.createElement('a');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.click();
      } catch { /* api() displays the error. */ }
    };
  });
  $$('[data-cv-delete]', host).forEach((button) => {
    button.onclick = async () => {
      if (!window.confirm('Delete this CV?')) return;
      try {
        await api(`${base}/${button.dataset.cvDelete}`, { method: 'DELETE' });
        go('cvs');
      } catch { /* api() displays the error. */ }
    };
  });
}

/* ================================================================== candidate */
async function viewApplications(host) {
  setHeader('My applications', TITLES.applications[1],
    `<button class="btn" id="refresh-apps"><svg class="ico"><use href="#i-refresh"/></svg>Refresh</button>
     <button class="btn primary" id="new-app"><svg class="ico"><use href="#i-upload"/></svg>New application</button>`);
  const [jobs, mine] = await Promise.all([api('/jobs'), api('/applications/mine')]);
  const titles = Object.fromEntries(jobs.map((job) => [job.job_id, job.title]));
  const details = await Promise.all(mine.map((app) => api(`/applications/${app.id}/status`, { quiet: true }).catch(() => null)));
  const slots = await Promise.all(mine.map((app) => api(`/applications/${app.id}/slot`, { quiet: true }).catch(() => null)));

  $('#refresh-apps').onclick = () => go('applications');
  $('#new-app').onclick = () => newApplicationModal(jobs);

  const counts = mine.reduce((acc, app) => { acc[app.status] = (acc[app.status] || 0) + 1; return acc; }, {});
  const summary = ['applied', 'parsed', 'screened', 'hr_review', 'shortlisted', 'interview', 'rejected']
    .filter((status) => counts[status])
    .map((status) => `<span class="badge ${status}">${esc(label(status))}: ${counts[status]}</span>`).join('');

  if (!mine.length) {
    host.innerHTML = `<div class="card">${emptyState('No applications yet.',
      '<button class="btn primary" id="empty-new">Start your first application</button>', 'i-file')}</div>`;
    $('#empty-new').onclick = () => newApplicationModal(jobs);
    return;
  }

  host.innerHTML = `
    <div class="card card-pad">
      <div class="row between">
        <div class="row">${summary}</div>
        <span class="muted small">${mine.length} application${mine.length === 1 ? '' : 's'}</span>
      </div>
    </div>
    <div class="grid two">${mine.map((app, index) => applicationCard(app, titles[app.job_id], details[index], slots[index])).join('')}</div>`;

  mine.forEach((app, index) => {
    const bookButton = $(`#book-${app.id}`);
    if (bookButton) bookButton.onclick = () => bookModal(app, titles[app.job_id]);
    const viewButton = $(`#timeline-${app.id}`);
    if (viewButton) viewButton.onclick = () => timelineModal(app, titles[app.job_id], details[index]);
  });
}

function applicationCard(app, title, statusData, slotData) {
  const history = (statusData && statusData.history) || [];
  const slot = slotData && slotData.slot;
  const steps = history.slice(-4).map((item) => `
    <li><span class="dot ${item.status === app.status ? '' : 'done'}"></span>
      <div><strong>${esc(label(item.status))}</strong><span>${esc(fmtDate(item.created_at, true))}${item.note ? ' - ' + esc(item.note) : ''}</span></div></li>`).join('');
  const action = app.status === 'shortlisted'
    ? `<button class="btn primary sm" id="book-${app.id}"><svg class="ico"><use href="#i-calendar"/></svg>Book interview</button>`
    : app.status === 'interview' && slot
      ? `<span class="badge interview">${esc(fmtDate(slot.start_at, true))}</span>`
      : '';
  return `
  <article class="card card-pad" style="display:grid;gap:12px">
    <div class="row between">
      <div class="stack">
        <h3 style="font-size:15px">${esc(title || app.job_id)}</h3>
        <span class="muted small">Application #${app.id} - ${esc(fmtDate(app.created_at))}</span>
      </div>
      ${statusBadge(app.status)}
    </div>
    ${app.hr_decision ? `<div class="row"><span class="badge ${app.hr_decision === 'approved' ? 'ok' : 'rejected'}">HR ${esc(app.hr_decision)}</span></div>` : ''}
    ${history.length ? `<ul class="timeline">${steps}</ul>` : '<p class="muted small">Waiting for the first step.</p>'}
    <div class="row between">
      <button class="btn ghost sm" id="timeline-${app.id}">Full history</button>
      <div class="row">${action}</div>
    </div>
  </article>`;
}

function timelineModal(app, title, statusData) {
  const history = (statusData && statusData.history) || [];
  openModal({
    title: title || app.job_id,
    subtitle: `Application #${app.id} - current status: ${label(app.status)}`,
    body: `<ul class="timeline">${history.map((item) => `
      <li><span class="dot done"></span><div><strong>${esc(label(item.status))}</strong>
      <span>${esc(fmtDate(item.created_at, true))} - by ${esc(item.actor_role || 'system')}${item.note ? ' - ' + esc(item.note) : ''}</span></div></li>`).join('')}</ul>
      ${app.hr_decision_reason ? `<div class="inline-note">HR reason: ${esc(app.hr_decision_reason)}</div>` : ''}`,
  });
}

function newApplicationModal(jobs) {
  const options = jobs.map((job) => `<option value="${esc(job.job_id)}">${esc(job.title)} (${esc(job.tier)})</option>`).join('');
  openModal({
    title: 'New application',
    subtitle: 'Pick a role, attach your CV (PDF or DOCX, up to 5 MB) and we start screening.',
    body: `
      <label class="field"><span>Role</span><select id="app-job">${options}</select></label>
      <div class="dropzone" id="app-drop">
        <svg class="ico"><use href="#i-upload"/></svg>
        <strong id="app-file-name">Drop your CV here or click to choose</strong>
        <span class="small">PDF or DOCX, text-based (scans are refused), up to 5 MB</span>
        <input type="file" id="app-file" accept=".pdf,.docx" class="hidden" />
      </div>
      <p class="hint">Your name, contact details and graduation year are removed before the score is computed.</p>`,
    footer: `<button class="btn" id="cancel-app">Cancel</button><button class="btn primary" id="submit-app">Apply and upload</button>`,
    onMount(root, close) {
      let file = null;
      const drop = $('#app-drop', root);
      const input = $('#app-file', root);
      drop.onclick = () => input.click();
      input.onchange = () => { if (input.files[0]) { file = input.files[0]; $('#app-file-name', root).textContent = file.name; } };
      ['dragenter', 'dragover'].forEach((type) => drop.addEventListener(type, (event) => { event.preventDefault(); drop.classList.add('drag'); }));
      ['dragleave', 'drop'].forEach((type) => drop.addEventListener(type, (event) => { event.preventDefault(); drop.classList.remove('drag'); }));
      drop.addEventListener('drop', (event) => {
        const dropped = event.dataTransfer.files[0];
        if (dropped) { file = dropped; $('#app-file-name', root).textContent = dropped.name; }
      });
      $('#cancel-app', root).onclick = close;
      $('#submit-app', root).onclick = async () => {
        if (!file) { toast('Choose your CV file first.', 'err'); return; }
        const button = $('#submit-app', root);
        button.disabled = true;
        button.textContent = 'Uploading...';
        try {
          const jobId = $('#app-job', root).value;
          const application = await api('/applications', { method: 'POST', body: { job_id: jobId } });
          const form = new FormData();
          form.append('file', file);
          const result = await api(`/applications/${application.id}/cv`, { method: 'POST', files: form });
          close();
          toast(`CV received. Status: ${label(result.status)}`, 'ok');
          go('applications');
        } catch (err) {
          if (err.status === 409) toast('You already applied to this role. Open it from the list.', 'err');
          button.disabled = false;
          button.textContent = 'Apply and upload';
        }
      };
    },
  });
}

async function bookModal(app, title) {
  const slots = await api('/slots');
  if (!slots.length) {
    openModal({ title: 'No open slots', subtitle: 'Every interview slot is taken right now.', body: '<div class="inline-note">Ask HR to open a new slot, then come back here.</div>' });
    return;
  }
  const byDay = slots.reduce((acc, slot) => {
    const key = new Date(slot.start_at).toISOString().slice(0, 10);
    (acc[key] = acc[key] || []).push(slot);
    return acc;
  }, {});
  const groups = Object.entries(byDay).slice(0, 8).map(([day, list]) => `
    <div class="stack">
      <span class="tag">${esc(fmtDay(day))}</span>
      <div class="chips">${list.map((slot) => `<button class="chip" data-slot="${slot.id}">${esc(fmtTime(slot.start_at))} - ${esc(fmtTime(slot.end_at))}</button>`).join('')}</div>
    </div>`).join('');
  openModal({
    title: 'Book your interview',
    subtitle: `${title || app.job_id} - application #${app.id}`,
    body: `<div class="stack" style="gap:14px">${groups}</div>
      <p class="hint">Times are shown in your local timezone. A slot disappears as soon as someone books it.</p>`,
    footer: `<button class="btn" id="cancel-book">Cancel</button>`,
    onMount(root, close) {
      $('#cancel-book', root).onclick = close;
      $$('[data-slot]', root).forEach((chip) => {
        chip.onclick = async () => {
          chip.disabled = true;
          try {
            const result = await api(`/applications/${app.id}/book`, { method: 'POST', body: { slot_id: Number(chip.dataset.slot) } });
            close();
            toast(`Interview booked for ${fmtDate(result.start_at, true)}`, 'ok');
            go('applications');
          } catch {
            chip.disabled = false;
          }
        };
      });
    },
  });
}

async function viewJobs(host) {
  const jobs = await api('/jobs');
  const options = jobs.map((job) => `<option value="${esc(job.job_id)}">${esc(job.title)}</option>`).join('');
  host.innerHTML = `
    <div class="card card-pad" style="display:grid;gap:12px">
      <div class="form-row">
        <label class="field" style="flex:1 1 260px"><span>Role</span><select id="ask-job">${options}</select></label>
        <button class="btn" id="ask-any">Not sure - find the best match</button>
      </div>
      <label class="field"><span>Your question</span>
        <textarea id="ask-question" placeholder="Which skills does this role need? How many years of experience?"></textarea></label>
      <div class="row between">
        <div class="chips">
          <button class="chip" data-q="Which skills does this role need?">Which skills does this role need?</button>
          <button class="chip" data-q="How many years of experience are required?">Years of experience?</button>
          <button class="chip" data-q="Which role needs OpenCV and computer vision?">Which role needs OpenCV?</button>
        </div>
        <button class="btn primary" id="ask-send"><svg class="ico"><use href="#i-search"/></svg>Ask</button>
      </div>
    </div>
    <div id="ask-log" class="chat-log"></div>`;

  const log = $('#ask-log');
  const ask = async (jobId) => {
    const question = $('#ask-question').value.trim();
    if (!question) { toast('Type a question first.', 'err'); return; }
    log.insertAdjacentHTML('beforeend', `<div class="bubble me"><span class="who">You</span><div>${esc(question)}</div></div>`);
    const pending = document.createElement('div');
    pending.className = 'bubble';
    pending.innerHTML = '<div class="skeleton" style="width:70%"></div><div class="skeleton" style="width:45%"></div>';
    log.appendChild(pending);
    try {
      const answer = await api('/jobs/ask', { method: 'POST', body: { question, job_id: jobId } });
      pending.outerHTML = answerBubble(answer);
      log.lastElementChild?.scrollIntoView({ block: 'nearest' });
    } catch {
      pending.remove();
    }
    $('#ask-question').value = '';
  };
  $('#ask-send').onclick = () => ask($('#ask-job').value || null);
  $('#ask-any').onclick = () => ask(null);
  $$('[data-q]', host).forEach((chip) => { chip.onclick = () => { $('#ask-question').value = chip.dataset.q; $('#ask-question').focus(); }; });
  $('#ask-question').addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') ask($('#ask-job').value || null);
  });
}

function answerBubble(answer) {
  const sources = (answer.sources || []).map((source) => `
    <span class="source"><svg class="ico" style="width:13px;height:13px"><use href="#i-book"/></svg>
      ${esc(source.doc)}${source.page ? ` - p.${esc(source.page)}` : ''}${source.section ? ` - ${esc(source.section)}` : ''}</span>`).join('');
  if (!answer.found) {
    return `<div class="bubble"><span class="who">TawzeefAI</span>
      <div class="notfound"><svg class="ico"><use href="#i-alert"/></svg><div>${esc(answer.answer)}</div></div></div>`;
  }
  return `<div class="bubble"><span class="who">TawzeefAI</span>
    <div class="answer-body" dir="auto">${esc(answer.answer)}</div>
    ${sources ? `<div class="sources">${sources}</div>` : ''}</div>`;
}

async function viewPolicy(host) {
  host.innerHTML = `
    <div class="grid side">
      <div class="card" style="display:grid">
        <div class="card-head"><h3>Ask the handbook</h3><span class="muted small">Arabic or English</span></div>
        <div class="card-pad" style="display:grid;gap:12px">
          <label class="field"><span>Your question</span>
            <textarea id="policy-question" placeholder="How many annual leave days do I get?"></textarea></label>
          <div class="row between">
            <div class="chips">
              <button class="chip" data-pq="How many annual leave days do I get?">Annual leave</button>
              <button class="chip" data-pq="When is the probation period over?">Probation</button>
              <button class="chip" data-pq="Can I work remotely?">Remote work</button>
              <button class="chip" data-pq="كام يوم اجازة سنوية؟">سؤال بالعربي</button>
            </div>
            <button class="btn primary" id="policy-send"><svg class="ico"><use href="#i-search"/></svg>Ask</button>
          </div>
          <div class="inline-note"><svg class="ico"><use href="#i-shield"/></svg>
            <div>Answers come only from the HR handbook. When the handbook does not contain the answer, it says so instead of guessing.</div></div>
        </div>
      </div>
      <div class="card" style="display:grid">
        <div class="card-head"><h3>Conversation</h3></div>
        <div class="card-pad"><div id="policy-log" class="chat-log">${emptyState('No questions yet.', '', 'i-chat')}</div></div>
      </div>
    </div>`;
  const log = $('#policy-log');
  const ask = async () => {
    const question = $('#policy-question').value.trim();
    if (!question) { toast('Type a question first.', 'err'); return; }
    if ($('.empty', log)) log.innerHTML = '';
    log.insertAdjacentHTML('beforeend', `<div class="bubble me"><span class="who">You</span><div dir="auto">${esc(question)}</div></div>`);
    const pending = document.createElement('div');
    pending.className = 'bubble';
    pending.innerHTML = '<div class="skeleton" style="width:80%"></div>';
    log.appendChild(pending);
    try {
      const answer = await api('/policy/ask', { method: 'POST', body: { question } });
      pending.outerHTML = answerBubble(answer);
      log.lastElementChild?.scrollIntoView({ block: 'nearest' });
    } catch {
      pending.remove();
    }
    $('#policy-question').value = '';
  };
  $('#policy-send').onclick = ask;
  $$('[data-pq]', host).forEach((chip) => { chip.onclick = () => { $('#policy-question').value = chip.dataset.pq; $('#policy-question').focus(); }; });
}

/* ================================================================== HR */
function volumeChart(volume) {
  if (!volume || !volume.length) return emptyState('No applications in this window.', '', 'i-chart');
  const width = 720;
  const height = 170;
  const padL = 28;
  const padB = 22;
  const rawMax = Math.max(1, ...volume.map((day) => day.applications));
  // Integer ticks only: small maxima get every value, larger ones get 0 / half / max with an even top.
  const axisMax = rawMax <= 4 ? rawMax : Math.ceil(rawMax / 2) * 2;
  const tickValues = rawMax <= 4
    ? Array.from({ length: axisMax + 1 }, (_, index) => index)
    : [0, axisMax / 2, axisMax];
  const step = (width - padL - 8) / volume.length;
  const barW = Math.max(3, Math.min(22, step - 4));
  const plotHeight = height - padB - 12;
  const bars = volume.map((day, index) => {
    const h = (plotHeight * day.applications) / axisMax;
    const x = padL + index * step + (step - barW) / 2;
    const y = height - padB - h;
    return `<rect class="bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(0, h).toFixed(1)}" rx="3"><title>${esc(day.date)}: ${day.applications}</title></rect>`;
  }).join('');
  const ticks = tickValues.map((value) => {
    const y = height - padB - (plotHeight * value) / axisMax;
    return `<line class="axis" x1="${padL}" y1="${y}" x2="${width - 4}" y2="${y}"></line>
      <text x="2" y="${y + 3}">${value}</text>`;
  }).join('');
  const labels = volume.map((day, index) => (index % Math.ceil(volume.length / 7) === 0
    ? `<text x="${(padL + index * step).toFixed(1)}" y="${height - 6}">${esc(day.date.slice(5))}</text>` : '')).join('');
  return `<svg class="chart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="Applications per day">
    <defs><linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#6366f1"/><stop offset="100%" stop-color="#0ea5a4"/></linearGradient></defs>
    ${ticks}${bars}${labels}</svg>`;
}

function funnelBars(funnel) {
  const max = Math.max(1, ...funnel.map((row) => row.reached));
  return `<div class="funnel">${funnel.filter((row) => row.reached > 0).map((row) => `
    <div class="funnel-row">
      <span>${esc(label(row.status))}</span>
      <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(2, (row.reached / max) * 100)}%"></div></div>
      <span class="num">${row.reached}</span>
    </div>`).join('')}</div>`;
}

async function viewDashboard(host) {
  setHeader('Dashboard', TITLES.dashboard, '<button class="btn" id="refresh-dash"><svg class="ico"><use href="#i-refresh"/></svg>Refresh</button>');
  const [metrics, recent] = await Promise.all([api('/hr/metrics'), api('/hr/applications?limit=8')]);
  const totals = metrics.totals || {};
  const tt = metrics.time_to_interview_hours || {};
  const jobs = await api('/jobs');
  const titles = Object.fromEntries(jobs.map((job) => [job.job_id, job.title]));
  $('#refresh-dash').onclick = () => go('dashboard');

  host.innerHTML = `
    <div class="grid kpi">
      ${kpi('Applications', totals.applications || 0, `${totals.candidates || 0} candidates, ${totals.jobs_with_applications || 0} roles`)}
      ${kpi('Shortlist rate', pct(totals.shortlist_rate), `${totals.shortlisted || 0} shortlisted`)}
      ${kpi('Interviews', totals.interviewed || 0, `${pct(totals.interview_rate)} of all applications`)}
      ${kpi('Median time to interview', tt.median === null || tt.median === undefined ? '-' : tt.median,
        tt.median === null || tt.median === undefined ? 'no interviews booked yet' : `hours (${tt.sample} applications)`, 'h')}
    </div>
    <div class="grid side">
      <div class="card">
        <div class="card-head"><h3>Screening funnel</h3><span class="muted small">applications that reached each step</span></div>
        <div class="card-pad">${funnelBars(metrics.funnel || [])}</div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Risk flags</h3><span class="muted small">profiles that need a human look</span></div>
        <div class="card-pad stack">
          ${Object.entries(metrics.flags || {}).map(([flag, count]) => `
            <div class="row between"><span>${esc(label(flag))}</span><span class="badge ${count ? 'flag' : 'ok'}">${count}</span></div>`).join('')}
          <div class="divider"></div>
          <div class="row between"><span class="muted">Parsed profiles</span><strong>${totals.parsed_profiles || 0}</strong></div>
          <div class="row between"><span class="muted">Rejected by HR</span><strong>${totals.rejected || 0}</strong></div>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-head"><h3>Applications per day</h3><span class="muted small">last ${metrics.window_days} days</span></div>
      <div class="card-pad">${volumeChart(metrics.volume || [])}</div>
    </div>
    <div class="card">
      <div class="card-head"><h3>Latest applications</h3><span class="muted small">${esc(metrics.note || '')}</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>#</th><th>Role</th><th>Status</th><th>HR decision</th><th>Applied</th></tr></thead>
          <tbody>${recent.length ? recent.map((app) => `
            <tr class="clickable" data-job="${esc(app.job_id)}">
              <td class="mono">${app.id}</td>
              <td>${esc(titles[app.job_id] || app.job_id)}</td>
              <td>${statusBadge(app.status)}</td>
              <td>${app.hr_decision ? `<span class="badge ${app.hr_decision === 'approved' ? 'ok' : 'rejected'}">${esc(app.hr_decision)}</span>` : '<span class="muted">-</span>'}</td>
              <td class="muted small">${esc(fmtDate(app.created_at))}</td>
            </tr>`).join('') : '<tr class="empty-row"><td colspan="5">No applications yet.</td></tr>'}</tbody>
        </table>
      </div>
    </div>`;
  $$('[data-job]', host).forEach((row) => { row.onclick = () => { state.pickJob = row.dataset.job; go('ranking'); }; });
}

function kpi(labelText, value, hint, unit = '') {
  return `<div class="card kpi-tile">
    <span class="kpi-label">${esc(labelText)}</span>
    <span class="kpi-value">${esc(value)}${unit ? `<small>${esc(unit)}</small>` : ''}</span>
    <span class="kpi-hint">${esc(hint || '')}</span>
  </div>`;
}

async function viewRanking(host) {
  const jobs = await api('/jobs');
  const jobId = state.pickJob && jobs.some((job) => job.job_id === state.pickJob) ? state.pickJob : jobs[0] && jobs[0].job_id;
  if (!jobId) { host.innerHTML = `<div class="card">${emptyState('No jobs in the catalog.', '', 'i-file')}</div>`; return; }
  const rows = await api(`/hr/jobs/${encodeURIComponent(jobId)}/ranking`);
  const options = jobs.map((job) => `<option value="${esc(job.job_id)}" ${job.job_id === jobId ? 'selected' : ''}>${esc(job.title)}</option>`).join('');
  setHeader('Ranking', TITLES.ranking[1],
    `<label class="field" style="min-width:260px"><select id="rank-job">${options}</select></label>
     <button class="btn" id="rank-refresh"><svg class="ico"><use href="#i-refresh"/></svg>Rescore</button>`);
  $('#rank-job').onchange = (event) => { state.pickJob = event.target.value; go('ranking'); };
  $('#rank-refresh').onclick = () => go('ranking');

  host.innerHTML = `
    <div class="grid kpi">
      ${kpi('Candidates', rows.length, 'with a parsed profile')}
      ${kpi('Above threshold', rows.filter((row) => row.total >= 60).length, 'score 60 or more')}
      ${kpi('Missing a must-have', rows.filter((row) => (row.flags || []).some((f) => f.startsWith('missing_must_have'))).length, 'flagged, never auto-rejected')}
      ${kpi('Waiting for HR', rows.filter((row) => ['hr_review', 'screened', 'parsed'].includes(row.status)).length, 'in review')}
    </div>
    <div class="card">
      <div class="card-head"><h3>Ranked shortlist</h3><span class="muted small">click a candidate for the full breakdown</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>#</th><th>Application</th><th>Score</th><th>Status</th><th>Flags</th><th></th></tr></thead>
          <tbody>${rows.length ? rows.map((row) => `
            <tr class="clickable" data-app="${row.application_id}">
              <td class="num">${row.rank}</td>
              <td class="mono">#${row.application_id}</td>
              <td>${scoreCell(row.total)}</td>
              <td>${statusBadge(row.status)}${row.hr_decision ? ` <span class="badge ${row.hr_decision === 'approved' ? 'ok' : 'rejected'}">${esc(row.hr_decision)}</span>` : ''}</td>
              <td>${(row.flags || []).length ? flagBadges(row.flags) : '<span class="muted small">-</span>'}</td>
              <td class="num"><button class="btn sm" data-open="${row.application_id}">Open</button></td>
            </tr>`).join('') : '<tr class="empty-row"><td colspan="6">No parsed applications for this role yet.</td></tr>'}</tbody>
        </table>
      </div>
    </div>`;
  const open = (appId) => candidateModal(rows.find((row) => row.application_id === Number(appId)), jobId);
  $$('[data-app]', host).forEach((row) => { row.onclick = (event) => { if (event.target.tagName !== 'BUTTON') open(row.dataset.app); }; });
  $$('[data-open]', host).forEach((button) => { button.onclick = () => open(button.dataset.open); });
}

function breakdownBars(breakdown, evidence) {
  const max = { must_have: 40, experience: 20, nice_to_have: 15, projects: 15, education: 10 };
  return `<div class="bars">${Object.entries(breakdown || {}).map(([key, value]) => `
    <div class="bar-row">
      <span>${esc(label(key))}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, (Number(value) / (max[key] || 40)) * 100)}%"></div></div>
      <span class="num">${Number(value).toFixed(1)}/${max[key] || ''}</span>
    </div>`).join('')}</div>`;
}

function evidenceList(evidence) {
  if (!evidence || !evidence.length) return '<p class="muted small">No evidence quotes for this candidate.</p>';
  return `<div class="evidence">${evidence.slice(0, 10).map((item) => `
    <div class="quote"><em>${esc(label(item.criterion))}${item.skill ? ' - ' + esc(item.skill) : ''}${item.in_evidence === false ? ' - listed only' : ''}</em>
      ${esc(item.quote)}</div>`).join('')}</div>`;
}

async function candidateModal(row, jobId) {
  if (!row) return;
  const [statusData, profile] = await Promise.all([
    api(`/applications/${row.application_id}/status`, { quiet: true }).catch(() => null),
    api(`/applications/${row.application_id}/profile`, { quiet: true }).catch(() => null),
  ]);
  const missing = (row.flags || []).filter((flag) => flag.startsWith('missing_must_have')).map((flag) => flag.split(':')[1]);
  const other = (row.flags || []).filter((flag) => !flag.startsWith('missing_must_have'));
  const history = (statusData && statusData.history) || [];
  openModal({
    title: `Application #${row.application_id}`,
    subtitle: `Score ${row.total.toFixed(1)} / 100 - ${label(row.status)}${row.hr_decision ? ' - HR ' + row.hr_decision : ''}`,
    wide: true,
    body: `
      <div class="grid two">
        <div class="stack" style="gap:14px">
          <div><span class="tag">Score breakdown</span>${breakdownBars(row.breakdown)}</div>
          <div><span class="tag">Missing mandatory skills</span>
            <div style="margin-top:6px">${missing.length ? chips(missing) : '<span class="badge ok">none</span>'}</div></div>
          <div><span class="tag">Other flags</span>
            <div style="margin-top:6px">${other.length ? flagBadges(other) : '<span class="muted small">none</span>'}</div></div>
          <div><span class="tag">Evidence</span><div style="margin-top:6px">${evidenceList(row.evidence)}</div></div>
        </div>
        <div class="stack" style="gap:14px">
          <div><span class="tag">Timeline</span>
            <ul class="timeline" style="margin-top:8px">${history.map((item) => `
              <li><span class="dot done"></span><div><strong>${esc(label(item.status))}</strong>
                <span>${esc(fmtDate(item.created_at, true))} - ${esc(item.actor_role)}</span></div></li>`).join('')}</ul></div>
          <div><span class="tag">CV checks</span>
            <div style="margin-top:6px">${profile ? flagBadges(profile.flags) : '<span class="muted small">no profile</span>'}</div></div>
          <div class="inline-note"><svg class="ico"><use href="#i-shield"/></svg>
            <div>The score only ever sees the masked profile. Original personal data is available to HR only, and every view is written to the audit log.</div></div>
          <button class="btn sm" id="show-pii">Show original personal data (audited)</button>
          <div id="pii-slot"></div>
        </div>
      </div>`,
    footer: `<button class="btn danger" id="reject-app">Reject with reason</button>
             <button class="btn success" id="approve-app">Approve (shortlist)</button>
             ${['shortlisted', 'interview', 'interviewed', 'offer'].includes(row.status)
               ? '<button class="btn primary" id="confirm-hire">Confirm final hire</button>' : ''}
             <button class="btn" id="close-detail">Close</button>`,
    onMount(root, close) {
      $('#close-detail', root).onclick = close;
      $('#approve-app', root).onclick = async (event) => {
        event.target.disabled = true;
        try {
          await api(`/hr/applications/${row.application_id}/approve`, { method: 'POST' });
          toast('Candidate shortlisted. They can book an interview now.', 'ok');
          close();
          go('ranking');
        } catch { event.target.disabled = false; }
      };
      $('#reject-app', root).onclick = () => rejectModal(row, close);
      const hireButton = $('#confirm-hire', root);
      if (hireButton) hireButton.onclick = async () => {
        if (!window.confirm('Confirm this final hire and grant the candidate employee access?')) return;
        hireButton.disabled = true;
        try {
          await api(`/hr/applications/${row.application_id}/confirm-hire`, { method: 'POST' });
          close();
          toast('Final hire confirmed.', 'ok');
          go('ranking');
        } catch { hireButton.disabled = false; }
      };
      $('#show-pii', root).onclick = async (event) => {
        event.target.disabled = true;
        try {
          const data = await api(`/applications/${row.application_id}/profile?include_pii=true`);
          const original = data.original || {};
          $('#pii-slot', root).innerHTML = `<dl class="kv">
            ${Object.entries(original).filter(([key, value]) => value && !['skills', 'experience', 'education', 'projects', 'raw_text', 'flags', 'languages'].includes(key))
              .map(([key, value]) => `<dt>${esc(label(key))}</dt><dd>${esc(String(value))}</dd>`).join('')}
          </dl>`;
          toast('Personal data view recorded in the audit log.', 'ok');
        } catch { event.target.disabled = false; }
      };
    },
  });
}

function rejectModal(row, closeParent) {
  openModal({
    title: `Reject application #${row.application_id}`,
    subtitle: 'A written reason is required. The candidate sees the decision, never the reason text.',
    body: `<label class="field"><span>Reason (required)</span>
        <textarea id="reject-reason" placeholder="Missing the mandatory SQL skill; experience is in a different field."></textarea></label>
      <div class="inline-note"><svg class="ico"><use href="#i-alert"/></svg>
        <div>Rejection is the only step that removes a candidate from the pipeline, and only HR can take it.</div></div>`,
    footer: `<button class="btn" id="cancel-reject">Cancel</button><button class="btn danger" id="confirm-reject">Reject application</button>`,
    onMount(root, close) {
      $('#cancel-reject', root).onclick = close;
      $('#confirm-reject', root).onclick = async (event) => {
        const reason = $('#reject-reason', root).value.trim();
        if (!reason) { toast('A written reason is required.', 'err'); return; }
        event.target.disabled = true;
        try {
          await api(`/hr/applications/${row.application_id}/reject`, { method: 'POST', body: { reason } });
          toast('Application rejected and recorded.', 'ok');
          close();
          if (closeParent) closeParent();
          go('ranking');
        } catch { event.target.disabled = false; }
      };
    },
  });
}

async function viewCalendar(host) {
  setHeader('Interviews', TITLES.calendar[1], '<button class="btn primary" id="new-slot"><svg class="ico"><use href="#i-calendar"/></svg>New slot</button>');
  const [slots, jobs] = await Promise.all([api('/slots/all'), api('/jobs')]);
  const titles = Object.fromEntries(jobs.map((job) => [job.job_id, job.title]));
  const open = slots.filter((slot) => !slot.booked_application_id);
  const booked = slots.filter((slot) => slot.booked_application_id);
  $('#new-slot').onclick = () => newSlotModal();
  host.innerHTML = `
    <div class="grid kpi">
      ${kpi('Open slots', open.length, 'upcoming and unbooked')}
      ${kpi('Booked', booked.length, 'interviews scheduled')}
      ${kpi('Next interview', booked.length ? fmtDate(booked.filter((s) => new Date(s.start_at) > new Date()).slice(-1)[0]?.start_at || booked[0].start_at, true) : '-', 'local time')}
    </div>
    <div class="card">
      <div class="card-head"><h3>Booked interviews</h3><span class="muted small">${booked.length} total</span></div>
      <div class="table-wrap"><table>
        <thead><tr><th>When</th><th>Interviewer</th><th>Application</th></tr></thead>
        <tbody>${booked.length ? booked.map((slot) => `
          <tr><td>${esc(fmtDate(slot.start_at, true))}</td><td>${esc(slot.interviewer)}</td>
          <td class="mono">#${esc(slot.booked_application_id)}</td></tr>`).join('')
          : '<tr class="empty-row"><td colspan="3">No interviews booked yet.</td></tr>'}</tbody>
      </table></div>
    </div>
    <div class="card">
      <div class="card-head"><h3>Open slots</h3><span class="muted small">candidates book these themselves once shortlisted</span></div>
      <div class="table-wrap"><table>
        <thead><tr><th>When</th><th>Interviewer</th><th>Duration</th></tr></thead>
        <tbody>${open.length ? open.slice(0, 40).map((slot) => `
          <tr><td>${esc(fmtDate(slot.start_at, true))}</td><td>${esc(slot.interviewer)}</td>
          <td class="muted">${Math.round((new Date(slot.end_at) - new Date(slot.start_at)) / 60000)} min</td></tr>`).join('')
          : '<tr class="empty-row"><td colspan="3">No open slots. Create one above.</td></tr>'}</tbody>
      </table></div>
    </div>`;
  void titles;
}

function newSlotModal() {
  const tomorrow = new Date(Date.now() + 86400000);
  const date = tomorrow.toISOString().slice(0, 10);
  openModal({
    title: 'Open an interview slot',
    subtitle: 'Candidates can book it as soon as they are shortlisted.',
    body: `<div class="form-row">
        <label class="field"><span>Date</span><input type="date" id="slot-date" value="${date}" /></label>
        <label class="field"><span>Start time</span><input type="time" id="slot-time" value="10:00" /></label>
        <label class="field"><span>Minutes</span><input type="number" id="slot-minutes" value="60" min="15" step="15" /></label>
      </div>
      <label class="field"><span>Interviewer</span><input type="text" id="slot-interviewer" value="HR Team" /></label>
      <p class="hint">Times are interpreted in your browser's timezone.</p>`,
    footer: `<button class="btn" id="cancel-slot">Cancel</button><button class="btn primary" id="create-slot">Create slot</button>`,
    onMount(root, close) {
      $('#cancel-slot', root).onclick = close;
      $('#create-slot', root).onclick = async (event) => {
        const start = new Date(`${$('#slot-date', root).value}T${$('#slot-time', root).value}:00`);
        const minutes = Number($('#slot-minutes', root).value || 60);
        if (Number.isNaN(start.getTime())) { toast('Pick a valid date and time.', 'err'); return; }
        event.target.disabled = true;
        try {
          await api('/slots', { method: 'POST', body: {
            start_at: start.toISOString(),
            end_at: new Date(start.getTime() + minutes * 60000).toISOString(),
            interviewer: $('#slot-interviewer', root).value || 'HR Team',
          } });
          close();
          toast('Slot created.', 'ok');
          go('calendar');
        } catch { event.target.disabled = false; }
      };
    },
  });
}

async function viewAudit(host) {
  const actions = ['', 'login', 'login_failed', 'access_denied', 'role_changed', 'application_created', 'cv_parsed', 'cv_rejected',
    'application_screened', 'application_approved', 'application_rejected', 'interview_booked', 'pii_viewed', 'slot_created'];
  const current = state.auditAction || '';
  const rows = await api(`/hr/audit?limit=200${current ? `&action=${encodeURIComponent(current)}` : ''}`);
  setHeader('Audit log', TITLES.audit[1],
    `<label class="field" style="min-width:220px"><select id="audit-action">${actions.map((action) =>
      `<option value="${esc(action)}" ${action === current ? 'selected' : ''}>${action ? esc(action) : 'All actions'}</option>`).join('')}</select></label>`);
  $('#audit-action').onchange = (event) => { state.auditAction = event.target.value; go('audit'); };
  host.innerHTML = `
    <div class="card">
      <div class="card-head"><h3>Events</h3><span class="muted small">${rows.length} shown, newest first</span></div>
      <div class="table-wrap scroll-y"><table>
        <thead><tr><th>When</th><th>Action</th><th>Actor</th><th>Entity</th><th>Details</th></tr></thead>
        <tbody>${rows.length ? rows.map((row) => `
          <tr><td class="muted small" style="white-space:nowrap">${esc(fmtDate(row.created_at, true))}</td>
            <td><span class="badge ${row.action.includes('denied') || row.action.includes('failed') ? 'rejected' : 'applied'}">${esc(row.action)}</span></td>
            <td>${row.actor_id ? `#${row.actor_id} <span class="muted small">${esc(row.actor_role)}</span>` : '<span class="muted small">anonymous</span>'}</td>
            <td class="mono">${esc(row.entity || '-')}${row.entity_id ? ' #' + esc(row.entity_id) : ''}</td>
            <td class="muted small mono" style="max-width:340px;overflow:hidden;text-overflow:ellipsis">${esc(JSON.stringify(row.details || {}))}</td></tr>`).join('')
          : '<tr class="empty-row"><td colspan="5">No events for this filter.</td></tr>'}</tbody>
      </table></div>
    </div>`;
}

/* ================================================================== admin */
async function viewUsers(host) {
  setHeader('Users', TITLES.users[1], '<button class="btn primary" id="new-user"><svg class="ico"><use href="#i-plus"/></svg>New user</button>');
  const users = await api('/admin/users');
  $('#new-user').onclick = () => newUserModal();
  const counts = users.reduce((acc, user) => { acc[user.role] = (acc[user.role] || 0) + 1; return acc; }, {});
  host.innerHTML = `
    <div class="grid kpi">
      ${Object.entries({ candidate: 'Candidates', employee: 'Employees', hr: 'HR', admin: 'Admins' })
        .map(([role, name]) => kpi(name, counts[role] || 0, 'accounts')).join('')}
    </div>
    <div class="card">
      <div class="card-head"><h3>Accounts</h3><span class="muted small">${users.length} total</span></div>
      <div class="table-wrap"><table>
        <thead><tr><th>#</th><th>Name</th><th>Email</th><th>Role</th><th>Actions</th></tr></thead>
        <tbody>${users.map((user) => `
          <tr><td class="mono">${user.id}</td>
            <td><div class="row" style="gap:10px"><div class="avatar sm">${esc(initials(user.full_name || user.email))}</div>${esc(user.full_name || '-')}</div></td>
            <td class="mono small">${esc(user.email)}</td>
            <td><span class="badge ${esc(user.role)}">${esc(user.role)}</span></td>
            <td><button class="btn" type="button" data-change-role="${user.id}">Change role</button></td></tr>`).join('')}</tbody>
      </table></div>
    </div>`;
  $$('[data-change-role]', host).forEach((button) => {
    button.onclick = () => {
      const user = users.find((account) => String(account.id) === button.dataset.changeRole);
      openModal({
        title: 'Change role',
        subtitle: user.full_name || user.email,
        body: `<label class="field"><span>Role</span><select id="account-role">
          ${['candidate', 'employee', 'hr', 'admin'].map((role) =>
            `<option value="${role}" ${role === user.role ? 'selected' : ''}>${role}</option>`).join('')}
          </select></label>`,
        footer: '<button type="button" class="btn primary" id="save-role">Save role</button>',
        onMount(root, close) {
          const save = $('#save-role', root);
          save.onclick = async () => {
            save.disabled = true;
            try {
              await api(`/admin/users/${user.id}/role`, {
                method: 'PATCH', body: { role: $('#account-role', root).value },
              });
              close();
              toast('Role saved.', 'ok');
              if (user.id === state.user.id) await bootApp();
              else go('users');
            } catch { save.disabled = false; }
          };
        },
      });
    };
  });
}

function newUserModal() {
  openModal({
    title: 'Create a user',
    subtitle: 'Admins create accounts directly, with no email verification step.',
    body: `<div class="form-row">
        <label class="field"><span>Full name</span><input type="text" id="nu-name" placeholder="Nour Hassan" /></label>
        <label class="field"><span>Role</span><select id="nu-role">
          <option value="candidate">candidate</option><option value="employee">employee</option>
          <option value="hr">hr</option><option value="admin">admin</option></select></label>
      </div>
      <label class="field"><span>Email</span><input type="email" id="nu-email" placeholder="name@example.com" /></label>
      <label class="field"><span>Password</span><input type="password" id="nu-password" placeholder="at least 8 characters" /></label>
      <div class="inline-note"><svg class="ico"><use href="#i-shield"/></svg>
        <div>The account is written to the audit log as <code>user_created_by_admin</code>.</div></div>`,
    footer: `<button class="btn" id="cancel-user">Cancel</button><button class="btn primary" id="create-user">Create user</button>`,
    onMount(root, close) {
      $('#cancel-user', root).onclick = close;
      $('#create-user', root).onclick = async (event) => {
        const payload = {
          full_name: $('#nu-name', root).value.trim(),
          role: $('#nu-role', root).value,
          email: $('#nu-email', root).value.trim(),
          password: $('#nu-password', root).value,
        };
        if (!payload.email || payload.password.length < 8) { toast('Email and a password of 8+ characters are required.', 'err'); return; }
        event.target.disabled = true;
        try {
          await api('/admin/users', { method: 'POST', body: payload });
          close();
          toast('User created.', 'ok');
          go('users');
        } catch { event.target.disabled = false; }
      };
    },
  });
}

function resultsTable(rows) {
  if (!rows || !rows.length) return '<p class="muted small">No rows.</p>';
  const columns = Object.keys(rows[0]).slice(0, 7);
  return `<div class="table-wrap"><table>
    <thead><tr>${columns.map((col) => `<th>${esc(label(col))}</th>`).join('')}</tr></thead>
    <tbody>${rows.slice(0, 20).map((row) => `<tr>${columns.map((col) => {
      const value = row[col];
      const text = typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value);
      return `<td class="${typeof value === 'number' ? 'num' : 'small'}">${esc(text.length > 60 ? text.slice(0, 60) + '...' : text)}</td>`;
    }).join('')}</tr>`).join('')}</tbody>
  </table></div>`;
}

function summaryGrid(summary) {
  if (!summary || typeof summary !== 'object') return '<p class="muted small">No summary.</p>';
  return `<dl class="kv">${Object.entries(summary).map(([key, value]) =>
    `<dt>${esc(label(key))}</dt><dd>${esc(typeof value === 'object' ? JSON.stringify(value) : String(value))}</dd>`).join('')}</dl>`;
}

async function viewSystem(host) {
  const isAdmin = state.user.role === 'admin';
  setHeader('System', TITLES.system[1], isAdmin ? '<button class="btn" id="reindex"><svg class="ico"><use href="#i-refresh"/></svg>Rebuild index</button>' : '');
  const [status, evaluations] = await Promise.all([
    api('/admin/rag/status', { quiet: true }).catch(() => null),
    api('/admin/evaluations', { quiet: true }).catch(() => null),
  ]);
  if (isAdmin && $('#reindex')) {
    $('#reindex').onclick = async (event) => {
      event.target.disabled = true;
      event.target.innerHTML = 'Rebuilding...';
      try {
        const result = await api('/admin/rag/reindex', { method: 'POST' });
        toast(`Index rebuilt: ${JSON.stringify(result.indexed)}`, 'ok');
        go('system');
      } catch { event.target.disabled = false; event.target.innerHTML = 'Rebuild index'; }
    };
  }
  const latest = (evaluations && evaluations.latest) || {};
  const cards = Object.entries(latest).map(([kind, entry]) => `
    <div class="card">
      <div class="card-head"><h3>${esc(kind)}</h3><span class="muted small mono">${esc(entry.name)}</span></div>
      <div class="card-pad stack">
        ${entry.meta ? `<div class="muted small">meta: <span class="mono">${esc(JSON.stringify(entry.meta))}</span></div>` : ''}
        ${entry.summary ? summaryGrid(entry.summary) : ''}
        ${entry.table ? resultsTable(entry.table) : ''}
        ${entry.rows !== undefined ? `<div class="row between"><span class="muted">rows</span><strong>${entry.rows} (${entry.passed || 0} passed)</strong></div>` : ''}
        ${entry.worst ? `<div class="muted small">worst: <span class="mono">${esc(JSON.stringify(entry.worst))}</span></div>` : ''}
        ${entry.error ? `<div class="badge rejected">${esc(entry.error)}</div>` : ''}
      </div>
    </div>`).join('');
  host.innerHTML = `
    <div class="grid two">
      <div class="card">
        <div class="card-head"><h3>Search index</h3><span class="muted small">pgvector chunks</span></div>
        <div class="card-pad stack">
          <div class="row between"><span class="muted">Indexed chunks</span><strong>${status ? esc(status.chunks) : '-'}</strong></div>
          <div class="row between"><span class="muted">Retrieval</span><span class="badge ok">hybrid (vector + keyword) then rerank</span></div>
          <div class="inline-note"><svg class="ico"><use href="#i-shield"/></svg>
            <div>Answers cite the handbook page or job description they came from. When nothing matches, the assistant says so instead of guessing.</div></div>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Evaluation results</h3><span class="muted small">committed runs, not recomputed</span></div>
        <div class="card-pad stack">
          ${evaluations ? `<div class="row between"><span class="muted">Files</span><strong>${(evaluations.files || []).length}</strong></div>` : '<p class="muted small">Not available for this account.</p>'}
          ${evaluations && evaluations.files ? `<div class="chips">${evaluations.files.map((file) => `<span class="chip static">${esc(file.name)}</span>`).join('')}</div>` : ''}
          <p class="hint">Runs under <code>evaluation/results/</code>. Re-run with <code>python -m evaluation.run_ranking</code> and friends, then reload this page.</p>
        </div>
      </div>
    </div>
    ${cards || ''}`;
}

/* ------------------------------------------------------------------ routes */
const VIEWS = {
  cvs: viewCVs,
  applications: viewApplications,
  jobs: viewJobs,
  policy: viewPolicy,
  dashboard: viewDashboard,
  ranking: viewRanking,
  calendar: viewCalendar,
  audit: viewAudit,
  users: viewUsers,
  system: viewSystem,
};
