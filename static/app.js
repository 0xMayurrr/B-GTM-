const state = {
  token: localStorage.getItem('onebox_token') || '',
  view: 'dashboard',
  settings: null,
  dashboard: null,
  campaigns: [],
  leadsOffset: 0,
  leadsLimit: 25,
  leadTotal: 0,
};

const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const short = (v, n = 60) => { const s = String(v ?? ''); return s.length > n ? s.slice(0, n) + '…' : s; };
const fmtTime = (v) => v ? v.replace('T', ' ').replace('Z', ' UTC') : '—';

function toast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add('hidden'), 4200);
}

async function api(path, opts = {}) {
  const headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
  if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
  const resp = await fetch(path, Object.assign({}, opts, { headers }));
  if (resp.status === 401) {
    state.token = '';
    localStorage.removeItem('onebox_token');
    showLogin();
    throw new Error('Authentication required');
  }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || ('HTTP ' + resp.status));
  return data;
}

function showLogin() {
  $('#app').classList.add('hidden');
  $('#login-screen').classList.remove('hidden');
  $('#login-password').value = '';
  $('#login-error').textContent = '';
}

function badge(value, map = {}) {
  const v = String(value || '—');
  let cls = '';
  if (['running', 'qualified', 'valid', 'CONNECTED', 'positive', 'meeting_booked', 'done', 'ok', 'mock_sent'].includes(v)) cls = 'good';
  else if (['paused', 'pending', 'draft', 'drafted', 'PENDING', 'pending_human_review', 'pending_no_provider', 'sent', 'queued_in_instantly'].includes(v)) cls = 'warn';
  else if (['stopped', 'failed', 'blocked', 'invalid', 'bounced', 'opted_out', 'suppressed', 'complained', 'error'].includes(v)) cls = 'bad';
  else if (['discovered', 'not_qualified', 'replied'].includes(v)) cls = 'blue';
  if (map[v]) cls = map[v];
  return `<span class="badge ${cls}">${esc(v)}</span>`;
}

async function doLogin(e) {
  e.preventDefault();
  try {
    const res = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ password: $('#login-password').value }) });
    state.token = res.token;
    localStorage.setItem('onebox_token', res.token);
    $('#login-screen').classList.add('hidden');
    $('#app').classList.remove('hidden');
    await refresh();
  } catch (err) {
    $('#login-error').textContent = err.message;
  }
}

function switchView(view) {
  state.view = view;
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === view));
  document.querySelectorAll('.view').forEach((v) => v.classList.toggle('hidden', v.id !== 'view-' + view));
  const titles = {
    dashboard: ['Dashboard', 'Real database metrics · auto-refreshes every 6s'],
    workflow: ['Workflow', 'Live 7-agent pipeline, active jobs & failures'],
    agents: ['AI Agents', 'OpenCode free model pool, assignments & live telemetry'],
    campaigns: ['Campaigns', 'Editable campaign configurations, AI ICP builder & controls'],
    leads: ['Leads', 'Researched businesses, audits, scores, email & LinkedIn drafts'],
    settings: ['Settings', 'Integrations, mode, locked policy & suppression'],
  };
  $('#view-title').textContent = titles[view][0];
  $('#view-subtitle').textContent = titles[view][1];
  refresh();
}

function renderBanner(d, s) {
  const b = $('#banner');
  if (d.emergency_stop) {
    b.className = 'banner danger';
    b.textContent = 'GLOBAL EMERGENCY STOP IS ACTIVE — all campaigns stopped and no outreach can proceed until cleared by a human admin.';
    b.classList.remove('hidden');
  } else if (d.mode === 'live') {
    b.className = 'banner';
    b.textContent = 'LIVE MODE — real delivery requires a valid HMAC-signed human approval, authorised Instantly account, lawful basis, and human activation in Instantly. No unapproved sends are possible.';
    b.classList.remove('hidden');
  } else {
    b.className = 'banner';
    b.textContent = 'REAL DATA · DRAFTS ONLY — discovery, OpenCode AI ICP, website audits, Hunter.io, drafts and Supabase are all REAL. Live email sending stays paused until approved.';
    b.classList.remove('hidden');
  }
  const pill = $('#mode-badge');
  pill.textContent = d.emergency_stop ? 'STOPPED' : (d.mode === 'live' ? 'LIVE SEND' : 'REAL DATA · NO SEND');
  pill.className = 'mode-pill ' + (d.emergency_stop ? 'stopped' : d.mode === 'live' ? 'live' : '');
  $('#sidebar-mode').textContent = d.emergency_stop ? 'EMERGENCY STOP' : (d.mode === 'live' ? 'LIVE SEND MODE' : 'DRAFTS ONLY');
  $('#sidebar-mode').className = 'mode-pill ' + (d.emergency_stop ? 'stopped' : d.mode === 'live' ? 'live' : '');
  $('#clear-stop-btn').classList.toggle('hidden', !d.emergency_stop);
  $('#worker-status').textContent = s ? 'Policy cap ' + (s.policy_limits.daily_sending_limit || 20) + '/day · min ICP ' + (s.policy_limits.min_icp_score || 80) : '';
}

function renderDashboard(d) {
  const m = d.metrics;
  const cards = [
    ['Total leads discovered', m.leads_discovered, 'Unique businesses in database'],
    ['Qualified leads', m.qualified_leads, 'ICP ≥ ' + (state.settings?.policy_limits.min_icp_score || 80)],
    ['Emails sent', m.emails_sent, 'Real sent events (webhook-verified)'],
    ['Replies received', m.replies_received, 'From replies + lead status'],
    ['Positive replies', m.positive_replies, 'Interested / meeting signal'],
    ['Meetings booked', m.meetings_booked, 'Confirmed meeting events'],
    ['Active campaigns', m.active_campaigns, 'Running, paused or queued'],
    ['Mock sends recorded', m.mock_sends, 'Simulated sends (no email transmitted)'],
  ];
  $('#metrics-grid').innerHTML = cards.map(([label, value, sub]) =>
    `<div class="metric"><div class="metric-label">${esc(label)}</div><div class="metric-value">${Number(value) || 0}</div><div class="metric-sub">${esc(sub)}</div></div>`
  ).join('');

  const statuses = d.leads_by_status || [];
  const max = Math.max(1, ...statuses.map((s) => s.count));
  $('#pipeline-chart').innerHTML = statuses.length
    ? statuses.map((s) => `<div class="bar-col"><div class="bar-value">${s.count}</div><div class="bar" style="height:${Math.max(3, Math.round(s.count / max * 120))}px"></div><div class="bar-label">${esc(s.status)}</div></div>`).join('')
    : '<div class="empty">No leads yet — start a campaign to populate the pipeline.</div>';

  const q = d.queue || {};
  $('#queue-box').innerHTML = [
    ['Pending jobs', q.pending], ['Running jobs', q.running], ['Completed jobs', q.done], ['Failed jobs', q.failed],
  ].map(([k, v]) => `<div class="queue-item"><div class="muted small">${k}</div><strong>${v || 0}</strong></div>`).join('');

  $('#activity-list').innerHTML = (d.recent_activity || []).length
    ? d.recent_activity.map((a) => `<div class="activity-row"><span class="activity-time">${esc(fmtTime(a.created_at))}</span><span class="level-${esc(a.level)}">${esc(a.message)}</span></div>`).join('')
    : '<div class="empty">No activity recorded yet.</div>';
}

function renderCampaigns() {
  const el = $('#campaigns-list');
  if (!state.campaigns.length) {
    el.innerHTML = '<div class="empty">No campaigns yet. Create one to begin.</div>';
    return;
  }
  el.innerHTML = state.campaigns.map((c) => {
    const ap = c.approval || {};
    return `<div class="campaign-card">
      <div class="campaign-top">
        <div><h3>${esc(c.name)}</h3><div class="muted small">${esc(c.id)} · ${badge(c.status)} · ${badge(c.mode === 'live' ? 'LIVE' : 'mock')} · Approval: ${badge(ap.valid ? 'valid' : 'invalid')}</div></div>
        <div class="campaign-actions">
          ${c.status === 'running' ? '<button class="btn btn-secondary btn-sm" data-act="pause" data-id="' + esc(c.id) + '">Pause</button>' : ''}
          ${c.status === 'paused' ? '<button class="btn btn-primary btn-sm" data-act="resume" data-id="' + esc(c.id) + '">Resume</button>' : ''}
          ${['draft', 'paused', 'running', 'queued'].includes(c.status) ? '<button class="btn btn-primary btn-sm" data-act="start" data-id="' + esc(c.id) + '">Start</button>' : ''}
          ${c.status !== 'stopped' && c.status !== 'draft' ? '<button class="btn btn-secondary btn-sm" data-act="stop" data-id="' + esc(c.id) + '">Stop</button>' : ''}
          <button class="btn btn-secondary btn-sm" data-act="edit" data-id="' + esc(c.id) + '">Edit</button>
          ${(c.status === 'stopped' || c.status === 'draft') ? '<button class="btn btn-danger btn-sm" data-act="delete" data-id="' + esc(c.id) + '">Delete</button>' : ''}
        </div>
      </div>
      <div class="campaign-meta">
        <span>Region: ${esc(c.region)}</span><span>Niches: ${esc((c.niches || []).join(', '))}</span>
        <span>Package: ${esc(c.package)}</span><span>Daily limit: ${esc(c.daily_limit)}</span>
        <span>Templates: ${(c.approved_templates || []).length}</span>
        <span>Consent basis: ${c.consent_basis ? esc(c.consent_basis) : '<span class="badge warn">unconfirmed</span>'}</span>
      </div>
      ${ap.errors && ap.errors.length ? '<div class="small" style="color:#92400e">Approval gate: ' + esc(short(ap.errors.join('; '), 220)) + '</div>' : '<div class="small muted">Signed by ' + esc(ap.approval_identity || '—') + ' · expires ' + esc(ap.expiry_date || '—') + '</div>'}
      ${c.last_error ? '<div class="small error-text">Last error: ' + esc(short(c.last_error, 240)) + '</div>' : ''}
    </div>`;
  }).join('');
}

function renderIcpPreview(icp) {
  const box = $('#icp-preview-card');
  if (!box) return;
  if (!icp || (!icp.summary && !icp.target_audience && !icp.industry)) {
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  const aiBadge = icp.ai_assisted
    ? `<span class="badge good">AI Generated · ${esc(icp.ai_model || 'OpenCode')}</span>`
    : `<span class="badge warn">Fallback (deterministic)</span>`;
  const chips = (arr, cls = 'blue') => (arr || []).length
    ? `<div class="tag-list">${arr.map((x) => `<span class="badge ${cls}">${esc(x)}</span>`).join('')}</div>`
    : '<span class="muted">—</span>';
  const bullets = (arr) => (arr || []).length
    ? `<ul style="margin:4px 0 0 18px;padding:0;">${arr.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`
    : '<span class="muted">—</span>';
  const pkgs = (icp.packages || []).length
    ? `<div class="tag-list" style="margin-top:4px;">${icp.packages.map((p) => `<span class="badge good">${esc(p.name)}: ${esc(p.price)}</span>`).join('')}</div>`
    : '<span class="muted">No published pricing cards detected</span>';

  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
      <strong>${esc(icp.business_name || icp.domain || 'Generated ICP')}</strong>
      ${aiBadge}
    </div>
    <div class="kv">
      <span>Industry</span><span>${esc(icp.industry || '—')}</span>
      <span>Summary</span><span>${esc(icp.summary || '—')}</span>
      <span>Target audience</span><span>${esc(icp.target_audience || '—')}</span>
      <span>Buyer personas</span><span>${chips(icp.buyer_personas, 'blue')}</span>
      <span>Pain points</span><span>${bullets(icp.pain_points)}</span>
      <span>Search queries</span><span>${chips(icp.search_queries, '')}</span>
      <span>Signals</span><span>${bullets(icp.qualification_signals)}</span>
      <span>Objections</span><span>${bullets(icp.objections)}</span>
      <span>Packages</span><span>${pkgs}</span>
    </div>`;
  box.classList.remove('hidden');
}

function openCampaignEditor(c) {
  const form = $('#campaign-form');
  form.reset();
  $('#campaign-form-error').textContent = '';
  $('#editor-title').textContent = c ? 'Edit campaign ' + c.id : 'New campaign';
  $('#package-select').innerHTML = Object.keys(state.settings?.packages || { Growth: {}, Starter: {}, Pro: {} })
    .map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join('');
  $('#icp-url-status').textContent = 'Scrapes public site metadata & runs OpenCode AI agent to build target audience, personas, pain points & packages.';
  $('#region-preset').value = '';
  if (c) {
    const crit = c.icp_criteria || {};
    form.id.value = c.id; form.id.readOnly = true;
    form.name.value = c.name; form.region.value = c.region; form.country.value = c.country; form.city.value = c.city;
    form.package.value = c.package; form.daily_limit.value = c.daily_limit;
    form.target_leads.value = crit.target_leads || 50;
    form.include_no_website.checked = Boolean(crit.include_no_website);
    form.business_name.value = crit.business_name || '';
    form.business_url.value = crit.business_url || '';
    form.custom_packages.value = JSON.stringify(crit.packages || [], null, 2);
    form.consent_basis.value = c.consent_basis || '';
    form.niches.value = (c.niches || []).join('\n');
    form.icp_criteria.value = JSON.stringify(crit, null, 2);
    form.approved_templates.value = JSON.stringify(c.approved_templates || [], null, 2);
    renderIcpPreview(crit);
  } else {
    form.id.readOnly = false;
    form.region.value = 'Dubai, UAE'; form.country.value = 'UAE'; form.city.value = 'Dubai';
    $('#region-preset').value = 'Dubai, UAE|UAE|Dubai';
    form.target_leads.value = 50;
    form.include_no_website.checked = false;
    form.business_name.value = '';
    form.business_url.value = '';
    form.custom_packages.value = '[]';
    form.niches.value = 'Real Estate Agencies';
    form.icp_criteria.value = JSON.stringify({ target_leads: 50, include_no_website: false }, null, 2);
    form.approved_templates.value = '[]';
    form.daily_limit.value = state.settings?.policy_limits.daily_sending_limit || 20;
    renderIcpPreview(null);
  }
  $('#campaign-editor').classList.remove('hidden');
  $('#campaign-editor').scrollIntoView({ behavior: 'smooth' });
}

async function saveCampaign(e) {
  e.preventDefault();
  const form = $('#campaign-form');
  let icpObj = {};
  try { icpObj = JSON.parse(form.icp_criteria.value || '{}'); } catch { $('#campaign-form-error').textContent = 'Invalid JSON in Ideal customer criteria'; return; }
  icpObj.target_leads = Math.max(1, Math.min(100, Number(form.target_leads.value) || 50));
  icpObj.include_no_website = Boolean(form.include_no_website.checked);
  icpObj.business_name = form.business_name.value.trim();
  icpObj.business_url = form.business_url.value.trim();
  try { icpObj.packages = JSON.parse(form.custom_packages.value || '[]'); } catch { $('#campaign-form-error').textContent = 'Invalid JSON in Product packages'; return; }
  const body = {
    id: form.id.value.trim(), name: form.name.value.trim(), region: form.region.value.trim(),
    country: form.country.value.trim(), city: form.city.value.trim(), package: form.package.value,
    daily_limit: Number(form.daily_limit.value), consent_basis: form.consent_basis.value.trim(),
    niches: form.niches.value.split('\n').map((x) => x.trim()).filter(Boolean),
    icp_criteria: icpObj,
    approved_templates: JSON.parse(form.approved_templates.value || '[]'),
  };
  try {
    const isEdit = form.id.readOnly;
    await api(isEdit ? '/api/campaigns/' + encodeURIComponent(body.id) : '/api/campaigns', {
      method: isEdit ? 'PUT' : 'POST', body: JSON.stringify(body),
    });
    $('#campaign-editor').classList.add('hidden');
    toast('Campaign saved');
    await refresh();
  } catch (err) { $('#campaign-form-error').textContent = err.message; }
}

async function campaignAction(act, id) {
  try {
    if (act === 'edit') {
      openCampaignEditor(state.campaigns.find((c) => c.id === id));
      return;
    }
    if (act === 'delete') {
      if (!confirm(`Delete campaign "${id}" and ALL of its leads, drafts, and jobs? This cannot be undone.`)) return;
      await api('/api/campaigns/' + encodeURIComponent(id), { method: 'DELETE' });
      toast('Campaign ' + id + ' deleted');
      await refresh();
      return;
    }
    const res = await api('/api/campaigns/' + encodeURIComponent(id) + '/' + act, { method: 'POST' });
    if (res.errors && res.errors.length) toast('BLOCKED: ' + res.errors.join('; ').slice(0, 300));
    else toast('Campaign ' + act + ' applied');
    await refresh();
  } catch (err) { toast(err.message); }
}

async function loadLeads() {
  const params = new URLSearchParams();
  const q = $('#lead-q').value.trim();
  const camp = $('#lead-campaign').value;
  const stage = $('#lead-stage').value;
  const score = $('#lead-min-score').value;
  if (q) params.set('q', q);
  if (camp) params.set('campaign_id', camp);
  if (stage) params.set('stage', stage);
  if (score) params.set('min_score', score);
  params.set('limit', state.leadsLimit);
  params.set('offset', state.leadsOffset);
  const data = await api('/api/leads?' + params.toString());
  state.leadTotal = data.total;
  const campNameById = Object.fromEntries(state.campaigns.map((c) => [c.id, c.name]));

  // Quick 1-click campaign filter pills above the Leads table.
  const tabsEl = $('#lead-campaign-tabs');
  if (tabsEl) {
    const pills = [
      `<button type="button" class="btn btn-sm ${!camp ? 'btn-primary' : 'btn-secondary'}" data-camp-pill="">All campaigns</button>`,
      ...state.campaigns.map((c) => `<button type="button" class="btn btn-sm ${camp === c.id ? 'btn-primary' : 'btn-secondary'}" data-camp-pill="${esc(c.id)}">${esc(c.name)} (${esc(c.id)})</button>`),
    ];
    tabsEl.innerHTML = pills.join('');
    tabsEl.querySelectorAll('[data-camp-pill]').forEach((b) => {
      b.onclick = () => {
        $('#lead-campaign').value = b.dataset.campPill || '';
        state.leadsOffset = 0;
        loadLeads();
      };
    });
  }

  $('#leads-body').innerHTML = data.rows.length ? data.rows.map((l) => `
    <tr class="clickable" data-lead="${l.id}">
      <td><strong>${esc(l.company_name)}</strong><div class="small muted">${esc(l.segment)} · <span class="badge blue">${esc(campNameById[l.campaign_id] || l.campaign_id)}</span></div></td>
      <td>${esc(l.city || l.region || '—')}<div class="small muted">${esc(l.area)}</div></td>
      <td>${esc(l.industry || '—')}</td>
      <td>
        ${l.public_email ? `<div>${esc(short(l.public_email, 38))}</div>` : ''}
        ${l.phone ? `<div class="small muted">${esc(short(l.phone, 24))}</div>` : ''}
        <div class="small" style="display:flex;gap:8px;flex-wrap:wrap;">
          ${l.email_source_url ? `<a href="${esc(l.email_source_url)}" target="_blank" rel="noopener">source</a>` : ''}
          ${l.whatsapp ? `<a href="${esc(l.whatsapp.startsWith('http') ? l.whatsapp : 'https://wa.me/' + l.whatsapp.replace(/[^0-9]/g, ''))}" target="_blank" rel="noopener">WA</a>` : ''}
          ${l.linkedin_url ? `<a href="${esc(l.linkedin_url)}" target="_blank" rel="noopener">LinkedIn</a>` : ''}
          ${l.instagram_url ? `<a href="${esc(l.instagram_url)}" target="_blank" rel="noopener">IG</a>` : ''}
          ${(!l.public_email && !l.phone && !l.whatsapp && !l.linkedin_url && !l.instagram_url) ? '<span class="muted">—</span>' : ''}
        </div>
      </td>
      <td><span class="badge ${l.icp_score >= 80 ? 'good' : l.icp_score >= 60 ? 'warn' : ''}">${l.icp_score || 0}</span></td>
      <td>${badge(l.audit_status || 'pending')}</td>
      <td>${badge(l.outreach_status)}</td>
      <td>${badge(l.reply_status || '—')}</td>
      <td class="small">${esc(fmtTime(l.last_contact_at))}</td>
      <td><button type="button" class="btn btn-danger btn-sm" data-delete-lead="${l.id}">Delete</button></td>
    </tr>`).join('') : '<tr><td colspan="10" class="empty">No matching leads. Run a campaign first.</td></tr>';
  $('#leads-pagination').innerHTML = `<span>Showing ${data.rows.length} of ${data.total}</span><span><button class="btn btn-secondary btn-sm" id="prev-leads" ${state.leadsOffset === 0 ? 'disabled' : ''}>Previous</button> <button class="btn btn-secondary btn-sm" id="next-leads" ${state.leadsOffset + state.leadsLimit >= data.total ? 'disabled' : ''}>Next</button></span>`;

  // Always keep campaign filter dropdown synced with live campaigns.
  const campSel = $('#lead-campaign');
  const prevCamp = campSel.value;
  campSel.innerHTML = '<option value="">All campaigns</option>' + state.campaigns.map((c) => `<option value="${esc(c.id)}">${esc(c.name)} (${esc(c.id)})</option>`).join('');
  if (state.campaigns.some((c) => c.id === prevCamp)) campSel.value = prevCamp;

  // Always keep stage filter dropdown synced with live stages.
  const stageSel = $('#lead-stage');
  const prevStage = stageSel.value;
  const knownStages = ['discovered', 'qualified', 'not_qualified', 'drafted', 'mock_sent', 'sent', 'replied', 'opted_out', 'bounced', 'suppressed', 'duplicate'];
  const liveStages = [...new Set([...knownStages, ...(await api('/api/leads?limit=200')).rows.map((r) => r.outreach_status)])].filter(Boolean);
  stageSel.innerHTML = '<option value="">All stages</option>' + liveStages.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
  if (liveStages.includes(prevStage)) stageSel.value = prevStage;
}

async function deleteLeadById(id) {
  if (!confirm('Delete this lead and its drafts/jobs? This cannot be undone.')) return;
  try {
    await api('/api/leads/' + id, { method: 'DELETE' });
    $('#lead-detail').classList.add('hidden');
    toast('Lead deleted');
    await loadLeads();
  } catch (err) { toast(err.message); }
}

async function openLeadDetail(id) {
  const l = await api('/api/leads/' + id);
  const f = l.audit_findings?.findings || {};
  const flags = f.opportunity_flags || [];
  $('#lead-detail').innerHTML = `<div class="panel-head-row"><h3>${esc(l.company_name)}</h3><div><button class="btn btn-danger btn-sm" id="delete-lead-btn" style="margin-right:6px;">Delete lead</button><button class="btn btn-secondary btn-sm" id="close-lead">Close</button></div></div>
    <div class="detail-grid">
      <div class="detail-block"><h4>Company &amp; research</h4><div class="kv">
        <span>Website</span><span>${l.website ? '<a href="' + esc(l.website) + '" target="_blank" rel="noopener">' + esc(l.website) + '</a>' : '—'}</span>
        <span>Location</span><span>${esc([l.area, l.city, l.country].filter(Boolean).join(', '))}</span>
        <span>Segment</span><span>${esc(l.segment)}</span>
        <span>Public email</span><span>${esc(l.public_email || '—')}</span>
        <span>Email source</span><span>${l.email_source_url ? '<a href="' + esc(l.email_source_url) + '" target="_blank" rel="noopener">' + esc(short(l.email_source_url, 60)) + '</a>' : '—'}</span>
        <span>Phone</span><span>${esc(l.phone || '—')}</span>
        <span>ICP score</span><span><strong>${l.icp_score}</strong> (${esc(l.qualification_status)})</span>
        <span>Sources</span><span>${(l.source_urls || []).map((u) => '<a href="' + esc(u) + '" target="_blank" rel="noopener">' + esc(short(u, 45)) + '</a>').join('<br>') || '—'}</span>
        <span>Research notes</span><span>${(l.research_notes || []).map(esc).join('<br>') || '—'}</span>
      </div></div>
      <div class="detail-block"><h4>Audit &amp; outreach</h4><div class="kv">
        <span>Audit status</span><span>${esc(l.audit_status || '—')}</span>
        <span>Title</span><span>${esc(short(f.title, 90))}</span>
        <span>Opportunities</span><span><div class="tag-list">${flags.map((x) => '<span class="badge warn">' + esc(x) + '</span>').join('') || '<span class="muted">None observed</span>'}</div></span>
        <span>Social links</span><span>${esc(Object.keys(f.social || {}).join(', ') || 'none observed')}</span>
        <span>Outreach</span><span>${badge(l.outreach_status)}</span>
        <span>Reply</span><span>${badge(l.reply_status || '—')}</span>
        <span>Last contact</span><span>${esc(fmtTime(l.last_contact_at))}</span>
      </div></div>
    </div>
    ${(() => {
      const r = (l.score_evidence && l.score_evidence.pain_point_report) || null;
      if (!r) return '';
      const statusCls = r.opportunity_status === 'strong_opportunity' ? 'good' : (r.opportunity_status === 'excluded_already_strong' ? 'bad' : 'warn');
      const evHtml = (r.supporting_evidence || []).length
        ? '<ul style="margin:4px 0 0 18px;padding:0;">' + r.supporting_evidence.map((e) => `<li><strong>${esc(e.category)}:</strong> ${esc(e.evidence)} ${e.source_url ? `<a href="${esc(e.source_url)}" target="_blank" rel="noopener">source</a>` : ''} <span class="badge blue">${esc(e.service)}</span></li>`).join('') + '</ul>'
        : '<span class="muted">No verified gaps observed.</span>';
      return `<div class="detail-block" style="margin-top:12px;background:#f9fafb;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
          <h4 style="margin:0;">Pain-Point Research Report</h4>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <span class="badge ${statusCls}">${esc(r.opportunity_status)}</span>
            <span class="badge">ICP Fit: ${esc(r.icp_fit?.label || '—')} (${esc(r.icp_fit?.score ?? 0)})</span>
            <span class="badge warn">Pain Evidence: ${esc(r.pain_point_evidence?.gap_count ?? 0)} gaps</span>
            <span class="badge blue">Solution Fit: ${esc(r.solution_fit?.label || '—')}</span>
            <span class="badge">Buying Intent: ${esc(r.buying_intent?.label || 'Unknown')}</span>
          </div>
        </div>
        <div class="kv">
          <span>Problems</span><span>${(r.problem_discovered || []).length ? esc(r.problem_discovered.join('; ')) : '—'}</span>
          <span>Evidence</span><span>${evHtml}</span>
          <span>Solutions (${esc(r.product_name || 'Campaign')})</span><span>${(r.recommended_services || []).length ? r.recommended_services.map((s) => '<span class="badge blue" style="margin-right:4px;">' + esc(s) + '</span>').join('') : '—'}</span>
          <span>Why approach</span><span>${esc(r.why_approach || r.excluded_reason || '—')}</span>
          <span>Opening angle</span><span>${r.opening_angle ? '<em>"' + esc(r.opening_angle) + '"</em>' : '<span class="muted">—</span>'}</span>
        </div>
      </div>`;
    })()}
    <h4>Sales pipeline &amp; revenue tracking</h4>
    <form id="lead-pipeline-form" class="inline-form" style="flex-wrap:wrap;margin-bottom:8px;">
      <select name="stage" style="padding:7px 9px;border:1px solid var(--border);border-radius:6px;">
        ${['discovered','researched','qualified','approved','contacted','replied','interested','meeting','proposal','won','lost'].map((st) => `<option value="${st}">${st}</option>`).join('')}
      </select>
      <input name="reason" placeholder="Transition reason (required for audit trail)">
      <input name="deal_value_usd" type="number" min="0" step="1" placeholder="Deal value ($)" style="max-width:130px;">
      <input name="revenue_collected_usd" type="number" min="0" step="1" placeholder="Collected ($)" style="max-width:130px;">
      <button type="submit" class="btn btn-primary btn-sm">Update stage</button>
    </form>
    ${(() => {
      const p = (l.score_evidence && l.score_evidence.pipeline) || {};
      const hist = p.history || [];
      return hist.length ? `<div class="small muted" style="margin-bottom:10px;">Collected: <strong>$${Number(p.revenue_collected_usd || 0).toLocaleString()}</strong> · History: ${hist.slice(-3).map((h) => `${esc(h.from)}→${esc(h.to)} (${esc(h.reason)})`).join(' | ')}</div>` : '';
    })()}
    <h4>Human verification &amp; eligibility (required before any live send)</h4>
    <form id="lead-human-form" class="inline-form">
      <select name="contact_eligibility_status"><option value="pending_human_review">Eligibility: pending</option><option value="eligible">Eligibility: eligible</option><option value="ineligible">Eligibility: ineligible</option></select>
      <select name="email_verification_status"><option value="pending_no_provider">Verification: pending</option><option value="valid">Verification: valid</option><option value="invalid">Verification: invalid</option></select>
      <input name="consent_basis" placeholder="Lawful basis" value="${esc(l.consent_basis || '')}">
      <button type="submit" class="btn btn-primary btn-sm">Save</button>
    </form>
    <h4>Outreach drafts <button type="button" class="btn btn-primary btn-sm" id="gen-draft-btn" style="margin-left:8px;">Generate email draft</button> <button type="button" class="btn btn-secondary btn-sm" id="gen-linkedin-btn" style="margin-left:4px;">Generate LinkedIn draft</button> ${(() => {
      const rawNum = (l.whatsapp || l.phone || '').trim();
      const digits = rawNum.replace(/\D+/g, '');
      const full = digits.length === 10 && '6789'.includes(digits[0]) ? '91' + digits : digits;
      if (full.length < 8) return '';
      const r = (l.score_evidence && l.score_evidence.pain_point_report) || {};
      const firstProb = (r.problem_discovered && r.problem_discovered[0]) ? r.problem_discovered[0].toLowerCase() : 'a quick growth opportunity';
      const msg = `Hi ${l.company_name} team, I looked at ${l.website || l.domain || 'your business'} and noticed ${firstProb}. Can I share 2 quick ideas to bring in more enquiries?`;
      return `<a class="btn btn-secondary btn-sm" style="margin-left:4px;text-decoration:none;" href="https://wa.me/${full}?text=${encodeURIComponent(msg)}" target="_blank" rel="noopener">Open WhatsApp draft</a>`;
    })()}</h4>
    <div id="lead-events-list" class="small">${(l.events || []).length ? l.events.map((e, idx) => (e.event_type === 'draft_created' || e.event_type === 'linkedin_draft_created')
      ? `<div class="detail-block" style="margin-top:10px;background:#f9fafb;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
            <div>${badge(e.event_type)} <span class="muted">${e.event_type === 'linkedin_draft_created' ? 'LinkedIn note' : 'Step ' + esc(e.step || 1)} · ${esc(fmtTime(e.created_at))}</span></div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${e.event_type === 'draft_created' ? `<button type="button" class="btn btn-secondary btn-sm regen-draft-btn" data-step="${esc(e.step || 1)}">Regenerate</button>` : ''}
              ${e.event_type === 'draft_created' ? `<button type="button" class="btn btn-secondary btn-sm copy-draft-btn" data-copy-type="subject" data-idx="${idx}">Copy subject</button>` : ''}
              <button type="button" class="btn btn-secondary btn-sm copy-draft-btn" data-copy-type="body" data-idx="${idx}">${e.event_type === 'linkedin_draft_created' ? 'Copy LinkedIn note' : 'Copy body'}</button>
              ${(e.event_type === 'draft_created' && l.public_email) ? `<button type="button" class="btn btn-primary btn-sm send-draft-btn" data-step="${esc(e.step || 1)}">Send email</button>` : ''}
            </div>
          </div>
          ${e.event_type === 'draft_created' ? `<div style="margin-bottom:4px;"><strong>To:</strong> ${esc(l.public_email || '—')}</div><div style="margin-bottom:8px;"><strong>Subject:</strong> ${esc(e.subject || '')}</div>` : ''}
          <pre style="white-space:pre-wrap;font-family:inherit;font-size:13px;line-height:1.5;margin:0;padding:10px;background:#fff;border:1px solid #e5e7eb;border-radius:6px;">${esc(e.body_preview || '')}</pre>
        </div>`
      : `<div class="activity-row"><span class="activity-time">${esc(fmtTime(e.created_at))}</span><span>${badge(e.event_type)} ${esc(e.subject || '')} ${e.body_preview ? '— ' + esc(short(e.body_preview, 120)) : ''}</span></div>`).join('') : '<span class="muted">No drafts or events yet.</span>'}</div>`;
  $('#lead-human-form [name="contact_eligibility_status"]').value = l.contact_eligibility_status || 'pending_human_review';
  $('#lead-human-form [name="email_verification_status"]').value = l.email_verification_status || 'pending_no_provider';
  const pipeInfo = (l.score_evidence && l.score_evidence.pipeline) || {};
  if ($('#lead-pipeline-form')) {
    $('#lead-pipeline-form [name="stage"]').value = pipeInfo.stage || l.outreach_status || 'discovered';
    if (pipeInfo.deal_value_usd) $('#lead-pipeline-form [name="deal_value_usd"]').value = pipeInfo.deal_value_usd;
    if (pipeInfo.revenue_collected_usd) $('#lead-pipeline-form [name="revenue_collected_usd"]').value = pipeInfo.revenue_collected_usd;
    $('#lead-pipeline-form').onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        const body = {
          stage: f.stage.value,
          reason: f.reason.value.trim(),
          deal_value_usd: f.deal_value_usd.value === '' ? null : Number(f.deal_value_usd.value),
          revenue_collected_usd: f.revenue_collected_usd.value === '' ? null : Number(f.revenue_collected_usd.value),
        };
        await api(`/api/leads/${id}/pipeline`, { method: 'PATCH', body: JSON.stringify(body) });
        toast('Pipeline updated -> ' + body.stage);
        await openLeadDetail(id);
      } catch (err) { toast(err.message); }
    };
  }
  $('#close-lead').onclick = () => $('#lead-detail').classList.add('hidden');
  $('#delete-lead-btn').onclick = () => deleteLeadById(id);
  document.querySelectorAll('.copy-draft-btn').forEach((btn) => {
    btn.onclick = async () => {
      const ev = (l.events || [])[Number(btn.dataset.idx)];
      if (!ev) return;
      const text = btn.dataset.copyType === 'subject' ? (ev.subject || '') : (ev.body_preview || '');
      try { await navigator.clipboard.writeText(text); toast(btn.dataset.copyType === 'subject' ? 'Subject copied' : 'Email body copied'); }
      catch { toast('Copy failed — select text manually'); }
    };
  });
  document.querySelectorAll('.regen-draft-btn').forEach((btn) => {
    btn.onclick = async () => {
      const step = Number(btn.dataset.step || 1);
      btn.disabled = true;
      btn.textContent = 'Regenerating…';
      try {
        await api(`/api/leads/${id}/draft?step=${step}&force=true`, { method: 'POST' });
        toast('Fresh draft generated!');
        await openLeadDetail(id);
      } catch (err) { toast(err.message); btn.disabled = false; btn.textContent = 'Regenerate'; }
    };
  });
  document.querySelectorAll('.send-draft-btn').forEach((btn) => {
    btn.onclick = async () => {
      const step = Number(btn.dataset.step || 1);
      if (!confirm(`Send Step ${step} email via hello@buildicy.com to ${l.public_email}?\n\nSafety checks (suppression, opt-out, daily limit 20/day, duplicate check) will run before sending.`)) return;
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Sending…';
      try {
        const r = await api(`/api/leads/${id}/send-draft?step=${step}`, { method: 'POST' });
        toast(`Email SENT to ${r.to}!`);
        await openLeadDetail(id);
      } catch (err) {
        toast('Blocked / failed: ' + err.message);
        btn.disabled = false;
        btn.textContent = orig;
      }
    };
  });
  $('#gen-draft-btn').onclick = async () => {
    const btn = $('#gen-draft-btn');
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Generating…';
    try {
      const r = await api('/api/leads/' + id + '/draft', { method: 'POST' });
      toast(r.created ? 'Email draft generated!' : 'Draft already exists: ' + (r.subject || ''));
      await openLeadDetail(id);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; btn.textContent = orig; }
  };
  $('#gen-linkedin-btn').onclick = async () => {
    const btn = $('#gen-linkedin-btn');
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Generating…';
    try {
      const r = await api('/api/leads/' + id + '/linkedin-draft', { method: 'POST' });
      toast(r.created ? 'LinkedIn draft generated!' : 'LinkedIn draft already exists');
      await openLeadDetail(id);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; btn.textContent = orig; }
  };
  $('#lead-human-form').onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api('/api/leads/' + id, { method: 'PATCH', body: JSON.stringify({
        contact_eligibility_status: f.contact_eligibility_status.value,
        email_verification_status: f.email_verification_status.value,
        consent_basis: f.consent_basis.value.trim(),
      }) });
      toast('Lead verification saved');
      await openLeadDetail(id);
    } catch (err) { toast(err.message); }
  };
  $('#lead-detail').classList.remove('hidden');
  $('#lead-detail').scrollIntoView({ behavior: 'smooth' });
}

function renderSettings(s) {
  const ints = s.integrations || {};
  $('#integrations-list').innerHTML = Object.entries(ints).map(([k, v]) => `
    <div class="integration-row"><div><strong>${esc(v.label)}</strong><small>${esc(v.purpose)}</small>
    <div class="small muted">Env: ${(v.required_env || []).map((e) => '<code>' + esc(e) + '</code>').join(' ')}</div></div>
    <div>${badge(v.status)} <button class="btn btn-secondary btn-sm" data-test="${esc(k)}">Test</button></div></div>`).join('');
  $('#credentials-box').innerHTML = `<p class="small muted">Copy <code>.env.example</code> to <code>.env</code> and fill in the credentials below. Secrets are never displayed in this UI or committed to git.</p>
    ${(s.required_credentials || []).map((e) => '<div><code>' + esc(e) + '</code></div>').join('') || '<p class="small">All optional credentials configured.</p>'}`;
  const f = $('#settings-form');
  Object.keys(state.settings.settings || {}).forEach((k) => { if (f.elements[k]) f.elements[k].value = state.settings.settings[k]; });
  $('#policy-box').innerHTML = `<div class="kv">
    <span>Daily limit cap</span><span>${esc(s.policy_limits.daily_sending_limit)}</span>
    <span>Minimum ICP</span><span>${esc(s.policy_limits.min_icp_score)}</span>
    <span>Max emails / prospect</span><span>${esc(s.policy_limits.max_emails_per_prospect)}</span>
    <span>Follow-up days</span><span>${esc((s.policy_limits.follow_up_days || []).join(', '))}</span>
    <span>AI may launch</span><span>${esc(String(s.policy_permissions.ai_may_launch_campaigns))}</span>
    <span>AI may raise limits</span><span>${esc(String(s.policy_permissions.ai_may_modify_sending_limits))}</span>
  </div><p class="small muted">Policy is human-locked; API rejects higher limits.</p>`;
}

async function loadSuppression() {
  const rows = await api('/api/suppression');
  $('#suppression-list').innerHTML = rows.length
    ? rows.map((r) => `<div class="activity-row"><span>${esc(r.email_or_domain)}</span><span class="muted">${esc(r.reason)} · ${esc(r.date_added)}</span></div>`).join('')
    : '<div class="muted small">Suppression list is empty.</div>';
}

function renderModelPool(pool) {
  const st = pool.provider_status || {};
  const totals = pool.totals || {};
  const active = pool.active_model || 'none yet';
  $('#model-pool-summary').textContent = `Transport: ${st.transport || 'unavailable'} · Free models: ${st.free_models_count || 0} · Active: ${active} · Requests: ${totals.requests || 0} · Failed: ${totals.failures || 0} · Fallbacks: ${totals.fallbacks_used || 0}`;
  const modelOpts = (pool.models || []).map((m) => `<option value="${esc(m.id)}">${esc(m.id)}</option>`).join('');
  $('#agent-model-list').innerHTML = (pool.agents || []).map((a) => `
    <div class="integration-row">
      <div><strong>${esc(a.label)}</strong><small>${esc(a.note)} ${a.uses_llm ? '' : '(deterministic)'}</small></div>
      <select class="agent-model-select" data-agent="${esc(a.agent)}">${modelOpts}</select>
    </div>`).join('');
  (pool.agents || []).forEach((a) => {
    const sel = document.querySelector(`.agent-model-select[data-agent="${a.agent}"]`);
    if (sel) sel.value = a.assigned_model;
  });
  const rows = (pool.models || []).map((m) => {
    const avail = m.available === true ? badge('available') : m.available === false ? badge('error') : '<span class="badge">untested</span>';
    const isActive = pool.active_model === m.id ? ' <span class="badge blue">active</span>' : '';
    return `<tr>
      <td><code>${esc(m.id)}</code>${isActive}${m.last_error ? `<div class="small muted">${esc(short(m.last_error, 45))}</div>` : ''}</td>
      <td>${avail}</td>
      <td>${esc(m.requests || 0)}</td>
      <td>${esc(m.failures || 0)}</td>
      <td>${m.avg_latency_ms ? esc(m.avg_latency_ms + ' ms') : '—'}</td>
      <td>${esc(m.fallbacks_used || 0)}</td>
      <td><button type="button" class="btn btn-secondary btn-sm" data-probe-model="${esc(m.id)}">Test</button></td>
    </tr>`;
  }).join('');
  $('#model-pool-table').innerHTML = `<table class="table">
    <thead><tr><th>Model</th><th>Status</th><th>Reqs</th><th>Fails</th><th>Avg ms</th><th>Fallbacks</th><th></th></tr></thead>
    <tbody>${rows}</tbody>
  </table>`;
}

async function loadModelPool() {
  try {
    const pool = await api('/api/models/pool');
    renderModelPool(pool);
  } catch (err) {
    $('#model-pool-summary').textContent = 'Model pool unavailable: ' + err.message;
  }
}

function renderMission(m) {
  const el = $('#mission-body');
  if (!el || !m) return;
  const pct = Math.min(100, Math.round(((m.actual_paid_clients || 0) / Math.max(1, m.target_paid_clients || 5)) * 100));
  $('#mission-badge').textContent = `${m.actual_paid_clients || 0} / ${m.target_paid_clients || 5} Paid Clients`;
  $('#mission-progress-fill').style.width = pct + '%';
  $('#mission-subtitle').textContent = `Revenue collected: $${Number(m.revenue_collected_usd || 0).toLocaleString()} · Remaining clients: ${m.remaining_clients} · Est. strong opps needed: ${m.remaining_opportunities_needed}`;

  const cr = m.conversion_rates || {};
  const best = m.best_performing || {};
  const campRows = (m.campaigns || []).map((c) => `<tr>
    <td><strong>${esc(c.name)}</strong><div class="small muted">${esc(c.product)}</div></td>
    <td>${esc(c.icp)}</td>
    <td>${c.leads}</td>
    <td><strong>${c.strong_opps}</strong></td>
    <td>${c.contacted}</td>
    <td>${c.positive}</td>
    <td>${c.meetings}</td>
    <td>${c.proposals}</td>
    <td><strong>${c.won}</strong></td>
    <td>$${Number(c.revenue_usd || 0).toLocaleString()}</td>
  </tr>`).join('');
  const recs = (m.recommendations || []).map((r) => `<li>${esc(r)}</li>`).join('');

  el.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
      <span class="badge good">Strong opps: ${m.strong_opportunities || 0}</span>
      <span class="badge">Contacted: ${m.contacted || 0}</span>
      <span class="badge">Replies: ${m.replies || 0} (${cr.reply_rate_pct || 0}%)</span>
      <span class="badge blue">Positive: ${m.positive_replies || 0}</span>
      <span class="badge blue">Meetings: ${m.meetings_booked || 0}</span>
      <span class="badge warn">Proposals: ${m.proposals_sent || 0}</span>
      <span class="badge good">Paid Won: ${m.actual_paid_clients || 0}</span>
      <span class="badge bad">Lost: ${m.lost || 0}</span>
    </div>
    ${best.campaign ? `<div class="small" style="margin-bottom:10px;"><strong>Best performing:</strong> ${esc(best.campaign)} · Product: <code>${esc(best.product)}</code> · ICP: <code>${esc(best.icp)}</code></div>` : ''}
    ${campRows ? `<div class="table-wrap" style="margin-bottom:10px;"><table class="table"><thead><tr><th>Campaign / Product</th><th>ICP</th><th>Leads</th><th>HOT</th><th>Contacted</th><th>Pos</th><th>Meet</th><th>Prop</th><th>Won</th><th>Revenue</th></tr></thead><tbody>${campRows}</tbody></table></div>` : ''}
    <div class="detail-block" style="background:#f9fafb;"><strong>Evidence-based next actions:</strong><ul style="margin:6px 0 0 18px;padding:0;">${recs}</ul></div>`;
}

async function loadWorkflow() {
  const sel = $('#workflow-campaign');
  if (sel) {
    const cur = sel.value;
    if (sel.options.length !== state.campaigns.length + 1) {
      sel.innerHTML = '<option value="">All campaigns</option>' + state.campaigns.map((c) => `<option value="${esc(c.id)}">${esc(c.name)} (${esc(c.id)})</option>`).join('');
      sel.value = cur;
    }
  }
  const cid = sel ? sel.value : '';
  const data = await api('/api/workflow' + (cid ? '?campaign_id=' + encodeURIComponent(cid) : ''));
  const st = data.provider_status || {};
  $('#workflow-subtitle').textContent = `Transport: ${st.transport || 'unavailable'} · Active model: ${data.active_model || 'none yet'} · Auto-refresh every 6s`;
  const stages = data.stages || [];
  $('#workflow-flow').innerHTML = stages.map((s, idx) => `
    <div class="wf-node wf-${esc(s.status)}">
      <div class="wf-title">${esc(s.label)}</div>
      <div>${badge(s.status)}</div>
      <div class="small muted"><code>${esc(short(s.assigned_model || 'deterministic', 28))}</code></div>
      <div class="wf-counts">
        <span>Run: <strong>${s.running}</strong></span>
        <span>Wait: <strong>${s.pending}</strong></span>
        <span>Done: <strong>${s.done}</strong></span>
        <span>Fail: <strong style="color:${s.failed ? 'var(--danger)' : 'inherit'}">${s.failed}</strong></span>
      </div>
      ${s.last_error ? `<div class="wf-error">${esc(short(s.last_error, 110))}</div>` : ''}
    </div>
    ${idx < stages.length - 1 ? '<div class="wf-arrow">→</div>' : ''}`).join('');

  const fails = data.failures || [];
  $('#workflow-failures').innerHTML = fails.length
    ? fails.map((f) => `<div class="activity-row"><span class="activity-time">${esc(fmtTime(f.updated_at || f.created_at))}</span><span>${badge(f.status)} <strong>${esc(f.job_type)}</strong> (${esc(f.campaign_id)}) — <span class="level-error">${esc(f.error || 'unknown error')}</span></span></div>`).join('')
    : '<div class="muted small">No failed or skipped jobs. Everything running clean!</div>';

  const jobs = data.recent_jobs || [];
  $('#workflow-jobs').innerHTML = jobs.length
    ? `<table class="table"><thead><tr><th>Job</th><th>Campaign</th><th>Status</th><th>Tries</th><th>Note</th></tr></thead><tbody>${jobs.map((j) => `<tr><td>${esc(j.job_type)}</td><td>${esc(j.campaign_id)}</td><td>${badge(j.status)}</td><td>${esc(j.attempts)}</td><td class="muted">${esc(short(j.error || 'ok', 60))}</td></tr>`).join('')}</tbody></table>`
    : '<div class="muted small">No jobs yet. Start a campaign to see live agent activity.</div>';
}

async function refresh() {
  try {
    const s = await api('/api/settings');
    state.settings = s;
    if (state.view === 'settings') { renderSettings(s); await loadSuppression(); }
    if (state.view === 'agents') { await loadModelPool(); }
    if (state.view === 'dashboard') {
      const [d, m] = await Promise.all([api('/api/dashboard'), api('/api/mission')]);
      state.dashboard = d;
      state.campaigns = d.campaigns || [];
      renderBanner(d, s);
      renderMission(m);
      renderDashboard(d);
    } else {
      state.campaigns = await api('/api/campaigns');
      const health = await api('/api/health');
      renderBanner({ mode: health.mode, emergency_stop: health.emergency_stop }, s);
      if (state.view === 'workflow') await loadWorkflow();
      if (state.view === 'campaigns') renderCampaigns();
      if (state.view === 'leads') await loadLeads();
    }
  } catch (err) {
    if (err.message !== 'Authentication required') toast(err.message);
  }
}

function wireEvents() {
  $('#login-form').addEventListener('submit', doLogin);
  document.querySelectorAll('.nav-item').forEach((b) => b.addEventListener('click', () => switchView(b.dataset.view)));
  $('#refresh-btn').addEventListener('click', refresh);
  const wfSel = $('#workflow-campaign');
  if (wfSel) wfSel.addEventListener('change', loadWorkflow);
  const chkRepBtn = $('#check-replies-btn');
  if (chkRepBtn) {
    chkRepBtn.addEventListener('click', async () => {
      const orig = chkRepBtn.textContent;
      chkRepBtn.disabled = true;
      chkRepBtn.textContent = 'Checking…';
      try {
        const r = await api('/api/replies/check', { method: 'POST' });
        if (!r.ok) toast('IMAP error: ' + (r.error || 'failed'));
        else toast(`Inbox checked (${r.scanned}): ${r.replies} reply, ${r.opt_outs} opt-out, ${r.bounces} bounce`);
        await refresh();
      } catch (err) { toast(err.message); }
      finally { chkRepBtn.disabled = false; chkRepBtn.textContent = orig; }
    });
  }
  $('#logout-btn').addEventListener('click', () => { state.token = ''; localStorage.removeItem('onebox_token'); showLogin(); });
  $('#emergency-btn').addEventListener('click', async () => {
    if (!confirm('Activate GLOBAL EMERGENCY STOP? All campaigns will stop immediately.')) return;
    try { await api('/api/safety/emergency-stop', { method: 'POST' }); toast('Emergency STOP activated'); await refresh(); } catch (e) { toast(e.message); }
  });
  $('#clear-stop-btn').addEventListener('click', async () => {
    if (!confirm('Clear emergency stop? Campaigns stay stopped until restarted.')) return;
    try { await api('/api/safety/clear-emergency-stop', { method: 'POST' }); toast('Emergency stop cleared'); await refresh(); } catch (e) { toast(e.message); }
  });
  $('#new-campaign-btn').addEventListener('click', () => openCampaignEditor(null));
  $('#cancel-editor').addEventListener('click', () => $('#campaign-editor').classList.add('hidden'));
  $('#campaign-form').addEventListener('submit', saveCampaign);
  $('#region-preset').addEventListener('change', (e) => {
    const val = e.target.value;
    if (!val) return;
    const [region, country, city] = val.split('|');
    const f = $('#campaign-form');
    f.region.value = region || '';
    f.country.value = country || '';
    f.city.value = city || '';
  });
  $('#icp-generate-btn').addEventListener('click', async () => {
    const url = $('#icp-url-input').value.trim();
    if (!url) { toast('Enter a website URL first'); return; }
    const btn = $('#icp-generate-btn');
    btn.disabled = true;
    $('#icp-url-status').textContent = 'Analyzing website...';
    try {
      const icp = await api('/api/icp/from-url', { method: 'POST', body: JSON.stringify({ url }) });
      const f = $('#campaign-form');
      if (icp.suggested_niches && icp.suggested_niches.length) {
        f.niches.value = icp.suggested_niches.join('\n');
      }
      f.target_leads.value = icp.target_leads || 50;
      f.include_no_website.checked = Boolean(icp.include_no_website);
      f.business_name.value = icp.business_name || icp.domain || '';
      f.business_url.value = icp.business_url || icp.source_url || '';
      f.custom_packages.value = JSON.stringify(icp.packages || [], null, 2);
      f.icp_criteria.value = JSON.stringify(icp, null, 2);
      const pkgCount = (icp.packages || []).length;
      renderIcpPreview(icp);
      $('#icp-url-status').textContent = icp.ai_assisted
        ? `AI ICP built by ${icp.ai_model || 'OpenCode'} for ${icp.domain} (${icp.industry}) · ${pkgCount} package(s) detected.`
        : `ICP built (fallback) for ${icp.domain} (${icp.industry}) · ${pkgCount} package(s) detected.`;
      toast('ICP generated from ' + icp.domain);
    } catch (err) {
      $('#icp-url-status').textContent = 'Error: ' + err.message;
      toast(err.message);
    } finally {
      btn.disabled = false;
    }
  });
  $('#campaigns-list').addEventListener('click', (e) => {
    const b = e.target.closest('[data-act]');
    if (b) campaignAction(b.dataset.act, b.dataset.id);
  });
  $('#lead-search-btn').addEventListener('click', () => { state.leadsOffset = 0; loadLeads(); });
  $('#lead-reset-btn').addEventListener('click', () => {
    $('#lead-q').value = '';
    $('#lead-campaign').value = '';
    $('#lead-stage').value = '';
    $('#lead-min-score').value = '';
    state.leadsOffset = 0;
    loadLeads();
  });
  $('#lead-campaign').addEventListener('change', () => { state.leadsOffset = 0; loadLeads(); });
  $('#lead-stage').addEventListener('change', () => { state.leadsOffset = 0; loadLeads(); });
  $('#export-xlsx-btn').addEventListener('click', async () => {
    const btn = $('#export-xlsx-btn');
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Preparing…';
    try {
      const params = new URLSearchParams();
      const q = $('#lead-q').value.trim();
      const camp = $('#lead-campaign').value;
      const stage = $('#lead-stage').value;
      const score = $('#lead-min-score').value;
      if (q) params.set('q', q);
      if (camp) params.set('campaign_id', camp);
      if (stage) params.set('stage', stage);
      if (score) params.set('min_score', score);
      const resp = await fetch('/api/leads/export-xlsx?' + params.toString(), {
        headers: { 'Authorization': 'Bearer ' + state.token },
      });
      if (!resp.ok) throw new Error('Excel export failed (HTTP ' + resp.status + ')');
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `onebox-leads-${camp || 'all'}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast('Excel sheet downloaded!');
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; btn.textContent = orig; }
  });
  $('#csv-import-btn').addEventListener('click', () => {
    if (!state.campaigns.length) { toast('Create a campaign first'); return; }
    $('#csv-file-input').click();
  });
  $('#csv-file-input').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const campId = $('#lead-campaign').value || (state.campaigns[0] && state.campaigns[0].id);
    if (!campId) { toast('Select a campaign first'); return; }
    const fd = new FormData();
    fd.append('campaign_id', campId);
    fd.append('file', file);
    try {
      const resp = await fetch('/api/leads/import-csv', {
        method: 'POST',
        headers: { 'Authorization': 'Bearer ' + state.token },
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || 'CSV import failed');
      toast(`Imported ${data.imported} lead(s) (${data.skipped} skipped) into ${data.campaign_id}`);
      await loadLeads();
    } catch (err) { toast(err.message); }
    finally { e.target.value = ''; }
  });
  $('#leads-body').addEventListener('click', (e) => {
    const delBtn = e.target.closest('[data-delete-lead]');
    if (delBtn) {
      e.stopPropagation();
      deleteLeadById(Number(delBtn.dataset.deleteLead));
      return;
    }
    const tr = e.target.closest('[data-lead]');
    if (tr) openLeadDetail(Number(tr.dataset.lead));
  });
  $('#leads-pagination').addEventListener('click', (e) => {
    if (e.target.id === 'prev-leads') { state.leadsOffset = Math.max(0, state.leadsOffset - state.leadsLimit); loadLeads(); }
    if (e.target.id === 'next-leads') { state.leadsOffset += state.leadsLimit; loadLeads(); }
  });
  $('#settings-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api('/api/settings', { method: 'PUT', body: JSON.stringify({ mode: f.mode.value, ai_provider: f.ai_provider.value, ai_model: f.ai_model.value, ai_base_url: f.ai_base_url.value, discovery_max_results: Number(f.discovery_max_results.value), sender_identity: f.sender_identity.value, postal_address: f.postal_address.value }) });
      toast('Settings saved'); await refresh();
    } catch (err) { toast(err.message); }
  });
  $('#integrations-list').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-test]');
    if (!b) return;
    try { const r = await api('/api/settings/test-integration/' + b.dataset.test, { method: 'POST' }); toast(r.integration + ': ' + r.message); await refresh(); }
    catch (err) { toast(err.message); }
  });
  $('#suppression-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    try { await api('/api/suppression', { method: 'POST', body: JSON.stringify({ email_or_domain: f.email_or_domain.value.trim(), reason: f.reason.value.trim() }) }); f.reset(); toast('Suppression added'); await loadSuppression(); }
    catch (err) { toast(err.message); }
  });
  $('#save-model-pool-btn').addEventListener('click', async () => {
    const assignments = {};
    document.querySelectorAll('.agent-model-select').forEach((sel) => { assignments[sel.dataset.agent] = sel.value; });
    try {
      const pool = await api('/api/models/pool', { method: 'PUT', body: JSON.stringify({ assignments }) });
      renderModelPool(pool);
      toast('Model pool assignments saved');
    } catch (err) { toast(err.message); }
  });
  $('#model-pool-table').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-probe-model]');
    if (!b) return;
    b.disabled = true;
    try {
      const r = await api('/api/models/pool/test', { method: 'POST', body: JSON.stringify({ model_id: b.dataset.probeModel }) });
      renderModelPool(r.pool);
      toast(r.result.ok ? `${r.result.model}: OK (${r.result.latency_ms} ms)` : `${r.result.model}: ${r.result.error}`);
    } catch (err) { toast(err.message); }
    finally { b.disabled = false; }
  });
}

async function boot() {
  wireEvents();
  if (!state.token) { showLogin(); return; }
  try {
    await api('/api/auth/me');
    $('#login-screen').classList.add('hidden');
    $('#app').classList.remove('hidden');
    await refresh();
  } catch { showLogin(); }
  setInterval(() => {
    if (!$('#login-screen').classList.contains('hidden')) return;
    // Never interrupt typing or open editors during live auto-refresh.
    const active = document.activeElement;
    if (active && ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName)) return;
    if (state.view === 'campaigns' && !$('#campaign-editor').classList.contains('hidden')) return;
    if (state.view === 'leads' && !$('#lead-detail').classList.contains('hidden')) return;
    if (state.view === 'settings') return;
    refresh();
  }, 6000);
}

boot();
