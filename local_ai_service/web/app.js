'use strict';
const $ = (id) => document.getElementById(id);
let token = '';
try { token = localStorage.getItem('labToken') || ''; } catch (e) { token = ''; }
$('token').value = token;

function esc(v) { return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function fmt(v, d = 3) { return typeof v === 'number' ? v.toFixed(d) : (v ?? '—'); }
function show(text, error) {
  const m = $('message'); m.textContent = text; m.className = 'message ' + (error ? 'error' : 'ok');
  clearTimeout(show.t); show.t = setTimeout(() => m.classList.add('hidden'), 6000);
}
async function api(path, method = 'GET', body) {
  const res = await fetch(path, { method, headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ? JSON.stringify(data.detail) : res.status + ' ' + res.statusText);
  return data;
}
function table(rows, cols) {
  if (!rows || !rows.length) return '<p class="subtle">Chưa có dữ liệu.</p>';
  return '<div class="scroll"><table><thead><tr>' + cols.map((c) => `<th>${esc(c[0])}</th>`).join('') + '</tr></thead><tbody>' +
    rows.map((r) => '<tr>' + cols.map((c) => `<td>${c[1](r)}</td>`).join('') + '</tr>').join('') + '</tbody></table></div>';
}
async function job(kind, path, body) {
  try { const r = await api(path, 'POST', body); show(`Đã tạo job ${r.job_id} (${kind}). Theo dõi ở tab Jobs.`); refreshJobs(); return r.job_id; }
  catch (e) { show(e.message, true); }
}
function statusPill(status) {
  const cls = status === 'SUCCEEDED' ? 'TOP' : (status === 'FAILED' || status === 'TIMED_OUT' ? 'BOTTOM' : 'MIDDLE');
  return `<span class="pill ${cls}">${esc(status)}</span>`;
}

/* ---------- tabs ---------- */
document.querySelectorAll('#tabs button').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('#tabs button, .tab').forEach((x) => x.classList.remove('active'));
  b.classList.add('active'); $(b.dataset.tab).classList.add('active'); load(b.dataset.tab);
}));
$('saveToken').onclick = () => { token = $('token').value.trim(); try { localStorage.setItem('labToken', token); } catch (e) {} load('overview'); };

/* ---------- overview ---------- */
function rankingTable(active) {
  if (!active.length) return '<p class="subtle">Chưa phát hành model nào.</p>';
  return active.map((a) => {
    const p = a.prediction; const rows = [...p.results].sort((x, y) => y.score - x.score);
    return `<div class="card"><h3>${esc(a.model.frequency)} · ${esc(a.model.method)} · cutoff ${esc(p.cutoff)} → ${esc(p.target_end)}</h3>
      <p class="warn">${esc(p.disclaimer)}</p>` + table(rows, [['Mã', (r) => esc(r.ticker)], ['Percentile', (r) => fmt(r.rank_percentile)],
      ['Nhóm', (r) => `<span class="pill ${r.bucket}">${r.bucket}</span>`], ['Score', (r) => fmt(r.score, 4)]]) + '</div>';
  }).join('');
}
function renderNotifications(o) {
  const box = $('autoNotice');
  const unread = (o.notifications || []).filter((n) => n.unread);
  if (!unread.length) { box.classList.add('hidden'); box.innerHTML = ''; return; }
  box.classList.remove('hidden');
  box.innerHTML = `<div class="row" style="justify-content:space-between"><strong>Thông báo AUTO (${unread.length} mới)</strong>
    <button id="btnAckNotices">Đã xem</button></div>` +
    table(unread, [['Job', (n) => esc(n.job_id)], ['Trạng thái', (n) => statusPill(n.status)], ['Watermark', (n) => esc(n.watermark)],
      ['Chi tiết', (n) => esc(n.summary)], ['Hoàn tất', (n) => esc(n.finished_at).slice(0, 19)]]);
  $('btnAckNotices').onclick = async () => { await api('/api/notifications/ack', 'POST', {}); loadOverview(); };
}
async function loadOverview() {
  const o = await api('/api/overview');
  const r = o.readiness || {};
  const card = (t, v, s) => `<div class="card stat"><span class="subtle">${t}</span><strong>${v}</strong><span class="subtle">${s || ''}</span></div>`;
  renderNotifications(o);
  $('overviewCards').innerHTML =
    card('Dữ liệu sẵn sàng', r.ready_to_train ? 'Đạt' : (r.checked_at ? 'Chưa đạt' : '—'), r.checked_at ? `kiểm tra ${r.checked_at.slice(0, 16)}` : 'Bấm kiểm tra ở tab Dữ liệu') +
    card('Mã đạt chuẩn', r.eligible_stocks ?? '—', `đến ${r.through || '—'}`) +
    card('Phần còn thiếu', r.gaps ? Object.entries(r.gaps).map(([k, v]) => `${k} ${v}`).join(' · ') || 'Không' : '—', `BCTC cần đến ${r.required_financial_quarter || '—'}`) +
    card('Backend', esc(o.backend.status), `${esc(o.backend.url)} · tài khoản ${o.backend.credentials_configured ? 'đã cấu hình' : 'chưa cấu hình'}`) +
    card('Tự động', o.auto.enabled ? 'Bật' : 'Tắt', `${o.auto.fill_data ? 'có bổ sung dữ liệu' : 'chỉ train'} · ${o.unread_notifications || 0} thông báo mới`) +
    card('Kho', `${o.counts.datasets} dataset · ${o.counts.experiments} thí nghiệm`, `${o.counts.models} model`);
  $('running').innerHTML = table(o.running, [['Job', (j) => esc(j.id)], ['Loại', (j) => esc(j.kind)], ['Trạng thái', (j) => esc(j.status)],
    ['', (j) => `<button class="danger" data-cancel-job="${j.id}">Huỷ</button>`]]);
  document.querySelectorAll('#running [data-cancel-job]').forEach((b) => b.onclick = async () => {
    try { await api(`/api/jobs/${b.dataset.cancelJob}/cancel`, 'POST', {}); show('Đã gửi yêu cầu huỷ job.'); loadOverview(); }
    catch (e) { show(e.message, true); }
  });
  $('activeRanking').innerHTML = rankingTable(o.active);
}

/* ---------- data ---------- */
async function loadData() {
  const [snaps, dsets, last] = await Promise.all([api('/api/snapshots'), api('/api/datasets'), api('/api/overview')]);
  $('dsSnapshot').innerHTML = snaps.map((s) => `<option value="${s.id}">${s.id} · ${esc(s.snapshot_time).slice(0, 16)}</option>`).join('');
  if (!$('dsDate').value && snaps[0]?.readiness?.through) $('dsDate').value = snaps[0].readiness.through;
  if (last.retention_defaults) {
    $('cleanKeep').value = last.retention_defaults.keep;
    $('cleanLogs').value = last.retention_defaults.keep_logs;
  }
  $('snapshotList').innerHTML = '<h3>Snapshots</h3>' + table(snaps, [['ID', (s) => esc(s.id)], ['Thời điểm', (s) => esc(s.snapshot_time)],
    ['Mã đạt', (s) => esc(s.readiness?.eligible_stocks)], ['Sẵn sàng', (s) => (s.readiness?.ready_to_train ? '✔' : '✘')]]);
  $('datasetList').innerHTML = '<h3>Datasets</h3>' + table(dsets, [['ID', (d) => esc(d.id)], ['Tên', (d) => esc(d.name)], ['Tần suất', (d) => esc(d.frequency)],
    ['BCTC', (d) => (d.financial ? '✔' : '')], ['Dòng', (d) => esc(d.summary.rows)], ['Origin', (d) => `${esc(d.summary.origins)} (${esc(d.summary.first_cutoff)} → ${esc(d.summary.last_cutoff)})`],
    ['Mã/origin mới nhất', (d) => esc(d.summary.latest_cohort)], ['SHA', (d) => `<code>${esc(d.sha256.slice(0, 12))}</code>`]]);
  const r = last.readiness;
  $('gapSummary').innerHTML = r ? `<p>Đến ${esc(r.through)}: <strong>${r.eligible_stocks}</strong> mã đạt · sẵn sàng: <strong>${r.ready_to_train ? 'có' : 'chưa'}</strong> ·
     thiếu: ${esc(JSON.stringify(r.gaps))} · VNINDEX đến ${esc(r.indexes?.VNINDEX?.last)}</p>` : '';
}
$('btnReadiness').onclick = () => job('readiness', '/api/readiness');
const kinds = () => [...document.querySelectorAll('.kind:checked')].map((x) => x.value);
$('btnFillDry').onclick = () => job('fill dry run', '/api/fill', { apply: false, kinds: kinds() });
$('btnFillApply').onclick = () => {
  if (!confirm('Bổ sung dữ liệu sẽ gọi backend thật và GHI vào DB nghiệp vụ qua ingestion → validation → build. Tiếp tục?')) return;
  job('fill', '/api/fill', { apply: true, kinds: kinds(), reason: 'Bổ sung dữ liệu từ Local AI Lab' });
};
$('btnSnapshot').onclick = () => job('snapshot', '/api/snapshots', { through: $('snapThrough').value || null });
$('btnDataset').onclick = () => job('dataset', '/api/datasets', { snapshot_id: $('dsSnapshot').value, frequency: $('dsFrequency').value,
  financial: $('dsFinancial').checked, business_date: $('dsDate').value });
$('btnAuditRepair').onclick = async () => {
  try {
    const res = await api('/api/audits/financial-repair', 'POST', {});
    $('maintenanceOut').classList.remove('hidden');
    $('maintenanceOut').textContent = JSON.stringify(res, null, 2);
    show(`Đã xuất biên nhận ${res.statement_count} BCTC.`);
  } catch (e) { show(e.message, true); }
};
async function runCleanup(dryRun) {
  if (!dryRun && !confirm('Thao tác này sẽ xoá vĩnh viễn các bản local cũ không còn được model ACTIVE / lịch sử phát hành tham chiếu. Tiếp tục?')) return;
  try {
    const res = await api('/api/maintenance/cleanup', 'POST', {
      keep: Number($('cleanKeep').value), keep_logs: Number($('cleanLogs').value), dry_run: dryRun,
    });
    $('maintenanceOut').classList.remove('hidden');
    $('maintenanceOut').textContent = JSON.stringify(res, null, 2);
    show(`${dryRun ? 'Xem trước' : 'Đã dọn'}: ${res.reclaim_mb} MB (${JSON.stringify(res.counts)})`);
    if (!dryRun) loadData();
  } catch (e) { show(e.message, true); }
}
$('btnCleanDry').onclick = () => runCleanup(true);
$('btnCleanApply').onclick = () => runCleanup(false);

/* ---------- experiments ---------- */
let options = null;
async function loadExperiments() {
  if (!options) {
    options = await api('/api/options');
    $('exFeatures').innerHTML = Object.keys(options.feature_sets).map((f) => `<option>${f}</option>`).join('');
    $('exSplit').innerHTML = Object.keys(options.split_strategies).map((s) => `<option>${s}</option>`).join('');
    $('exSplit').onchange = () => { const d = { ...options.split_strategies[$('exSplit').value] }; $('exSplitParams').value = JSON.stringify(d, null, 1); };
    $('exSplit').onchange();
    $('exAlgorithms').value = JSON.stringify(options.algorithms, null, 1);
    $('exDevEnd').value = options.default_config.development_end; $('exRetroStart').value = options.default_config.retrospective_start;
  }
  const [dsets, exps] = await Promise.all([api('/api/datasets'), api('/api/experiments')]);
  $('exDataset').innerHTML = dsets.map((d) => `<option value="${d.id}">${esc(d.name)} (${d.id})</option>`).join('');
  $('experimentList').innerHTML = table(exps, [['ID', (e) => `<a href="#" data-exp="${e.id}">${esc(e.id)}</a>`], ['Dataset', (e) => esc(e.dataset_id)],
    ['Cách chia', (e) => esc(e.config.split.strategy)], ['Trạng thái', (e) => esc(e.status)], ['Chọn', (e) => esc(e.summary.selected)],
    ['Challenger', (e) => esc(e.summary.challenger)], ['Gate', (e) => e.summary.gate ? Object.entries(e.summary.gate).map(([k, v]) => `${k}:${v ? '✔' : '✘'}`).join(' ') : '—'],
    ['', (e) => (e.status === 'COMPLETE_RESEARCH' ? `<button data-train="${e.id}">Train model</button>` : '')]]);
  document.querySelectorAll('[data-exp]').forEach((a) => a.onclick = (ev) => { ev.preventDefault(); experimentDetail(a.dataset.exp); });
  document.querySelectorAll('[data-train]').forEach((b) => b.onclick = () => job('train', '/api/models', { experiment_id: b.dataset.train }));
}
function metricRows(m) {
  return Object.entries(m || {}).map(([k, v]) => ({ k, ...v }));
}
async function experimentDetail(id) {
  const e = await api('/api/experiments/' + id); const r = e.result || {};
  const cols = [['Phương pháp', (x) => esc(x.k)], ['Origin', (x) => esc(x.origins)], ['AUC/origin', (x) => fmt(x.origin_auc)], ['IC', (x) => fmt(x.rank_ic)],
    ['t (NW)', (x) => fmt(x.rank_ic_t, 2)], ['IC>0', (x) => fmt(x.positive_ic_fraction, 2)], ['Top−Bottom', (x) => fmt(x.top_minus_bottom, 4)], ['BA', (x) => fmt(x.ba)]];
  const years = (t) => { const ms = Object.keys(t || {}); const ys = [...new Set(ms.flatMap((m) => Object.keys(t[m])))].sort();
    return table(ms.map((m) => ({ m, ...t[m] })), [['Phương pháp', (x) => esc(x.m)], ...ys.map((y) => [y, (x) => `<span class="${x[y] < 0 ? 'neg' : 'pos'}">${fmt(x[y])}</span>`])]); };
  $('experimentDetail').innerHTML = `<div class="card"><h2>Thí nghiệm ${esc(id)} · ${esc(r.status)}</h2>
    <p>Được chọn: <strong>${esc(r.selected)}</strong> · baseline mạnh nhất: ${esc(r.baseline)} · challenger: ${esc(r.challenger)}</p>
    <p>Gate: ${r.gate ? Object.entries(r.gate).map(([k, v]) => `<span class="pill ${v ? 'TOP' : 'BOTTOM'}">${k}</span>`).join(' ') : '—'}</p>
    <h3>Giai đoạn phát triển (dùng để chọn)</h3>${table(metricRows(r.development), cols)}
    <h3>Hồi cứu (chỉ để xem — đã xem nhiều lần, không phải bằng chứng)</h3>${table(metricRows(r.retrospective), cols)}
    <h3>IC trung bình theo năm — phát triển</h3>${years(r.yearly_ic?.development)}
    <h3>IC trung bình theo năm — hồi cứu</h3>${years(r.yearly_ic?.retrospective)}
    <details><summary>Cấu hình đã khoá</summary><pre>${esc(JSON.stringify(e.config, null, 1))}</pre></details></div>`;
}
$('btnExperiment').onclick = () => {
  let split, algorithms;
  try { split = { strategy: $('exSplit').value, parameters: JSON.parse($('exSplitParams').value || '{}') }; algorithms = JSON.parse($('exAlgorithms').value); }
  catch (e) { return show('JSON không hợp lệ: ' + e.message, true); }
  job('experiment', '/api/experiments', { dataset_id: $('exDataset').value, config: { feature_set: $('exFeatures').value, target: $('exTarget').value,
    split, algorithms, development_end: $('exDevEnd').value, retrospective_start: $('exRetroStart').value } });
};

/* ---------- models ---------- */
async function loadModels() {
  const [models, preds, fw, dsets] = await Promise.all([api('/api/models'), api('/api/predictions'), api('/api/forward'), api('/api/datasets')]);
  $('modelList').innerHTML = table(models, [['ID', (m) => esc(m.id)], ['Tần suất', (m) => esc(m.frequency)], ['Phương pháp', (m) => esc(m.method)],
    ['Cutoff', (m) => esc(m.artifact.fit_cutoff)], ['Trạng thái', (m) => `<span class="pill ${m.status === 'ACTIVE' ? 'TOP' : 'MIDDLE'}">${esc(m.status)}</span>`],
    ['Thí nghiệm', (m) => esc(m.experiment_id)], ['', (m) => (m.status !== 'ACTIVE' ? `<button data-pub="${m.id}">Phát hành</button>` : '')]]);
  document.querySelectorAll('[data-pub]').forEach((b) => b.onclick = async () => {
    const reason = prompt('Lý do phát hành (bắt buộc). Đây là xếp hạng tham khảo, không phải khuyến nghị đầu tư:');
    if (!reason) return;
    try { await api(`/api/models/${b.dataset.pub}/publish`, 'POST', { reason }); show('Đã phát hành.'); loadModels(); } catch (e) { show(e.message, true); }
  });
  $('predictionList').innerHTML = table(preds, [['ID', (p) => esc(p.id)], ['Model', (p) => esc(p.model_id)], ['Cutoff', (p) => esc(p.cutoff)],
    ['Đích', (p) => esc(p.target_end)], ['Timing', (p) => esc(p.timing)], ['Mã', (p) => esc(p.payload.results.length)]]);
  $('fwPrediction').innerHTML = preds.map((p) => `<option value="${p.id}">${p.id} · ${esc(p.cutoff)}</option>`).join('');
  $('fwDataset').innerHTML = dsets.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join('');
  $('forwardList').innerHTML = table(fw, [['Dự báo', (f) => esc(f.prediction_id)], ['Trạng thái', (f) => esc(f.status)], ['IC', (f) => fmt(f.metrics?.rank_ic)],
    ['AUC', (f) => fmt(f.metrics?.auc)], ['Top−Bottom', (f) => fmt(f.metrics?.top_minus_bottom, 4)]]);
}
$('btnRollback').onclick = async () => {
  const reason = prompt('Lý do rollback:'); if (!reason) return;
  try { await api('/api/models/rollback', 'POST', { frequency: $('rbFrequency').value, reason }); show('Đã rollback.'); loadModels(); } catch (e) { show(e.message, true); }
};
$('btnForward').onclick = () => job('forward', '/api/forward', { prediction_id: $('fwPrediction').value, observed_dataset_id: $('fwDataset').value });

/* ---------- auto ---------- */
async function loadAuto() {
  const [a, o] = await Promise.all([api('/api/auto'), api('/api/options')]);
  $('autoEnabled').checked = a.enabled; $('autoFill').checked = a.fill_data; $('autoTrain').checked = a.train; $('autoInterval').value = a.interval_minutes;
  $('pipelineConfig').textContent = JSON.stringify(o.pipeline, null, 1);
}
$('btnAutoSave').onclick = async () => {
  try { await api('/api/auto', 'PUT', { enabled: $('autoEnabled').checked, fill_data: $('autoFill').checked, train: $('autoTrain').checked,
    interval_minutes: Number($('autoInterval').value) }); show('Đã lưu cấu hình tự động.'); } catch (e) { show(e.message, true); }
};
$('btnPipeline').onclick = () => job('pipeline', '/api/pipeline', { fill_data: $('plFill').checked, train: true,
  through: $('plThrough').value || null, reason: $('plReason').value });

/* ---------- jobs ---------- */
async function refreshJobs() {
  const list = await api('/api/jobs');
  $('jobList').innerHTML = table(list, [['ID', (j) => `<a href="#" data-job="${j.id}">${esc(j.id)}</a>`], ['Loại', (j) => esc(j.kind)], ['Trigger', (j) => esc(j.trigger)],
    ['Trạng thái', (j) => statusPill(j.status)],
    ['Tạo lúc', (j) => esc(j.created_at).slice(0, 19)], ['Lỗi', (j) => esc(j.error)],
    ['', (j) => (j.status === 'QUEUED' || j.status === 'RUNNING' ? `<button class="danger" data-cancel="${j.id}">Huỷ</button>` : '')]]);
  document.querySelectorAll('[data-job]').forEach((a) => a.onclick = async (ev) => { ev.preventDefault(); const j = await api('/api/jobs/' + a.dataset.job); $('jobLog').textContent = j.log || JSON.stringify(j.result, null, 1); });
  document.querySelectorAll('[data-cancel]').forEach((b) => b.onclick = async () => {
    try { await api(`/api/jobs/${b.dataset.cancel}/cancel`, 'POST', {}); show('Đã gửi yêu cầu huỷ job.'); refreshJobs(); }
    catch (e) { show(e.message, true); }
  });
}

const loaders = { overview: loadOverview, data: loadData, experiments: loadExperiments, models: loadModels, auto: loadAuto, jobs: refreshJobs };
async function load(tab) { if (!token) return show('Nhập service token (file data/service_token.txt) rồi bấm Lưu.', true); try { await loaders[tab](); } catch (e) { show(e.message, true); } }
load('overview');
setInterval(() => { const t = document.querySelector('#tabs button.active').dataset.tab; if (t === 'jobs' || t === 'overview') load(t); }, 15000);
