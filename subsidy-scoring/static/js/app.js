/* ═══════════════════════════════════════════════
   AgriScore KZ — Frontend JavaScript
   ═══════════════════════════════════════════════ */

const API = '';   // same origin

let currentPage = 1;
let currentProducerId = null;
let chartsInitialized = { overview: false, analytics: false };

// ─── Page Navigation ───────────────────────────────────────────────────────
const PAGE_TITLES = {
  'overview': 'Обзор системы',
  'scoring': 'Скоринг производителей',
  'new-app': 'Оценить новую заявку',
  'analytics': 'Аналитика',
};

function showPage(name) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

  document.getElementById('page-' + name).classList.add('active');
  document.querySelector(`[data-page="${name}"]`).classList.add('active');

  document.getElementById('page-title').textContent = PAGE_TITLES[name];
  document.getElementById('breadcrumb-current').textContent = PAGE_TITLES[name];

  if (name === 'overview' && !chartsInitialized.overview) initOverview();
  if (name === 'analytics' && !chartsInitialized.analytics) initAnalytics();
  if (name === 'scoring') loadApplicants();
  if (name === 'new-app') loadFilters('na-region', 'na-direction');
}

// ─── Utility ───────────────────────────────────────────────────────────────
function fmtNum(n) { if (!n && n !== 0) return '—'; return Number(n).toLocaleString('ru-RU'); }
function fmtMoney(n) { return fmtNum(Math.round(n)) + ' ₸'; }
function fmtPct(n) { return (n ?? 0).toFixed(1) + '%'; }

function scoreClass(score) {
  if (score >= 80) return 'excellent';
  if (score >= 65) return 'high';
  if (score >= 45) return 'medium';
  return 'low';
}

function statusClass(status) {
  const map = {
    'Исполнена': 'Исполнена',
    'Одобрена': 'Одобрена',
    'Отклонена': 'Отклонена',
    'Отозвано': 'Отозвано',
    'Получена': 'Получена',
  };
  return 'status-' + (map[status] || 'default');
}

function rankBadge(rank) {
  if (rank === 1) return `<span class="rank-badge gold">🥇</span>`;
  if (rank === 2) return `<span class="rank-badge silver">🥈</span>`;
  if (rank === 3) return `<span class="rank-badge bronze">🥉</span>`;
  return `<span class="rank-badge">${rank}</span>`;
}

// ─── Chart defaults ─────────────────────────────────────────────────────────
Chart.defaults.color = '#111111';
Chart.defaults.font.family = 'Inter';
Chart.defaults.font.weight = '600';

const PALETTE = [
  '#4f46e5', '#10b981', '#f59e0b', '#ef4444', '#3b82f6',
  '#8b5cf6', '#ec4899', '#06b6d4', '#f97316', '#84cc16'
];

/**
 * Returns a color between soft slate and inDrive lime based on value weight.
 * @param {number} val Current value
 * @param {number} max Maximum value in the set
 * @param {number} alpha Opacity
 */
function getHeatColor(val, max, alpha = 1) {
  const ratio = Math.min(val / (max || 1), 1);
  // Transition from #e2e8f0 (226, 232, 240) to #c6ff00 (198, 255, 0)
  const r = Math.round(226 + ratio * (198 - 226));
  const g = Math.round(232 + ratio * (255 - 232));
  const b = Math.round(240 + ratio * (0 - 240));
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

// ─── Overview ───────────────────────────────────────────────────────────────
async function initOverview() {
  chartsInitialized.overview = true;

  const stats = await fetch(API + '/api/stats').then(r => r.json());
  document.getElementById('kpi-total-apps').textContent = fmtNum(stats.total_applications);
  document.getElementById('kpi-total-producers').textContent = fmtNum(stats.total_producers);
  document.getElementById('kpi-total-amount').textContent = fmtMoney(stats.total_amount);
  document.getElementById('kpi-avg-score').textContent = (stats.avg_score ?? '—');
  document.getElementById('kpi-avg-compliance').textContent = ((stats.avg_compliance * 100).toFixed(1) + '%');

  // Status chart (donut)
  const statuses = stats.status_distribution || {};
  new Chart(document.getElementById('chart-status'), {
    type: 'doughnut',
    data: {
      labels: Object.keys(statuses),
      datasets: [{ data: Object.values(statuses), backgroundColor: PALETTE, borderWidth: 0 }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { position: 'right', labels: { font: { size: 11 }, boxWidth: 12, padding: 12 } },
        tooltip: { callbacks: { label: ctx => ` ${ctx.label}: ${fmtNum(ctx.parsed)}` } },
      },
      cutout: '65%',
    },
  });

  // Directions chart (horizontal bar)
  const dirData = await fetch(API + '/api/charts/directions').then(r => r.json());
  const top8 = dirData.slice(0, 8);
  const maxCount = Math.max(...top8.map(d => d.count), 1);

  new Chart(document.getElementById('chart-directions'), {
    type: 'bar',
    data: {
      labels: top8.map(d => d.name.replace('Субсидирование в ', '').replace('Субсидирование ', '')),
      datasets: [{
        label: 'Кол-во заявок',
        data: top8.map(d => d.count),
        backgroundColor: top8.map(d => getHeatColor(d.count, maxCount, 0.85)),
        borderRadius: 6,
        borderSkipped: false,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      indexAxis: 'y',
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { color: 'rgba(255,255,255,0.04)' }, ticks: { font: { size: 11 } } },
        y: { grid: { display: false }, ticks: { font: { size: 11 } } },
      },
    },
  });

  // Regions table
  const regData = await fetch(API + '/api/charts/regions').then(r => r.json());
  const totalAmt = regData.reduce((s, r) => s + r.total_amount, 0);
  const maxRegAmt = Math.max(...regData.map(r => r.total_amount), 1);
  const tbody = document.getElementById('regions-tbody');
  tbody.innerHTML = regData.map((r, i) => {
    const pct = (r.total_amount / totalAmt * 100).toFixed(1);
    const color = getHeatColor(r.total_amount, maxRegAmt);
    return `
    <tr>
      <td>${rankBadge(i + 1)}</td>
      <td style="font-weight:600;color:var(--text-primary)">${r.name}</td>
      <td>${fmtNum(r.count)}</td>
      <td style="color:${color};font-weight:900;filter:brightness(0.7)">${fmtMoney(r.total_amount)}</td>
      <td>
        <div class="region-bar-wrap">
          <div class="region-bar">
            <div class="region-bar-fill" style="width:${pct}%; background:${color}"></div>
          </div>
          <span class="region-pct">${pct}%</span>
        </div>
      </td>
    </tr>`;
  }).join('');
}

// ─── Scoring table ──────────────────────────────────────────────────────────
async function loadApplicants() {
  const region = document.getElementById('filter-region')?.value || '';
  const direction = document.getElementById('filter-direction')?.value || '';
  const minScore = document.getElementById('filter-min-score')?.value || 0;
  const sortBy = document.getElementById('filter-sort')?.value || 'final_score';

  const params = new URLSearchParams({
    page: currentPage, per_page: 20,
    sort_by: sortBy, sort_dir: 'desc',
    min_score: minScore,
  });
  if (region) params.set('region', region);
  if (direction) params.set('direction', direction);

  const tbody = document.getElementById('scoring-tbody');
  tbody.innerHTML = `<tr><td colspan="9" class="loading-row">⏳ Загрузка данных...</td></tr>`;

  const data = await fetch(API + '/api/applicants?' + params).then(r => r.json());

  document.getElementById('scoring-meta').textContent =
    `Найдено: ${fmtNum(data.total)} производителей · Стр. ${data.page} из ${data.pages}`;

  const globalRankStart = (currentPage - 1) * 20;
  const maxAmt = Math.max(...data.data.map(p => p.total_amount), 1);
  tbody.innerHTML = data.data.map((p, i) => {
    const rank = globalRankStart + i + 1;
    const cls = scoreClass(p.score);
    const srPct = p.success_rate;
    const color = getHeatColor(p.total_amount, maxAmt);
    return `
      <tr onclick="openProducerModal('${p.id}')" style="cursor:pointer">
        <td>${rankBadge(rank)}</td>
        <td style="font-family:monospace;font-size:11px;color:var(--text-muted)">${p.id.slice(-8)}</td>
        <td><span class="score-badge ${cls}">${p.score}</span></td>
        <td>
          <div class="success-bar-wrap">
            <div class="success-bar"><div class="success-bar-fill" style="width:${srPct}%"></div></div>
            <span style="font-size:12px">${srPct}%</span>
          </div>
        </td>
        <td>${fmtNum(p.total_applications)}</td>
        <td style="font-weight:900;color:${color};filter:brightness(0.7)">${fmtMoney(p.total_amount)}</td>
        <td style="font-size:12px">${p.direction.replace('Субсидирование в ', '').replace('Субсидирование ', '')}</td>
        <td style="font-size:12px">${p.region}</td>
        <td><button class="btn-detail" onclick="event.stopPropagation();openProducerModal('${p.id}')">Детали</button></td>
      </tr>`;
  }).join('');

  // Pagination
  renderPagination(data.page, data.pages);
}

function renderPagination(current, total) {
  const el = document.getElementById('pagination');
  if (total <= 1) { el.innerHTML = ''; return; }

  let html = '';
  const pages = [];
  if (current > 1) pages.push({ label: '←', val: current - 1 });
  for (let p = Math.max(1, current - 2); p <= Math.min(total, current + 2); p++) pages.push({ label: p, val: p });
  if (current < total) pages.push({ label: '→', val: current + 1 });

  html = pages.map(p => `
    <button class="page-btn ${p.val === current && typeof p.val === 'number' && p.label !== '←' && p.label !== '→' ? 'active' : ''}"
            onclick="goPage(${p.val})">${p.label}</button>
  `).join('');
  el.innerHTML = html;
}

function goPage(n) { currentPage = n; loadApplicants(); }

// ─── Filters ────────────────────────────────────────────────────────────────
async function loadFilters(regionId = 'filter-region', directionId = 'filter-direction') {
  const filters = await fetch(API + '/api/filters').then(r => r.json());

  [regionId, 'filter-region', 'na-region'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = `<option value="">Все регионы</option>` +
      filters.regions.map(r => `<option value="${r}"${r === cur ? ' selected' : ''}>${r}</option>`).join('');
  });

  [directionId, 'filter-direction', 'na-direction'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = `<option value="">Все направления</option>` +
      filters.directions.map(d => `<option value="${d}"${d === cur ? ' selected' : ''}>${d}</option>`).join('');
  });
}

// ─── Producer Modal ─────────────────────────────────────────────────────────
async function openProducerModal(id) {
  currentProducerId = id;
  document.getElementById('modal-overlay').style.display = 'block';
  document.getElementById('producer-modal').style.display = 'flex';
  document.getElementById('producer-modal').style.flexDirection = 'column';

  // Reset
  document.getElementById('modal-title').textContent = `Производитель #${id.slice(-8)}`;
  document.getElementById('modal-sub').textContent = 'Загрузка...';
  document.getElementById('modal-history').innerHTML = '<tr><td colspan="5" class="loading-row">⏳</td></tr>';
  document.getElementById('grok-text-modal').innerHTML =
    `<button class="btn-primary btn-grok" onclick="loadGrokExplanation('${id}')">Получить объяснение AI</button>`;

  const data = await fetch(API + `/api/applicant/${id}`).then(r => r.json());

  const cls = scoreClass(data.score);

  document.getElementById('modal-sub').textContent =
    `${data.direction} · ${data.region} · ${data.district}`;

  document.getElementById('modal-score-badge').textContent = data.score;
  document.getElementById('modal-score-badge').style.color =
    cls === 'excellent' ? '#22d3ee' : cls === 'high' ? '#34d399' : cls === 'medium' ? '#fbbf24' : '#f87171';

  // Stats grid
  document.getElementById('modal-stats-grid').innerHTML = [
    { val: data.score_label_ru, label: 'Уровень приоритета' },
    { val: fmtPct(data.success_rate), label: 'Успешных заявок' },
    { val: fmtNum(data.total_applications), label: 'Всего заявок' },
    { val: fmtMoney(data.total_amount), label: 'Получено субсидий' },
    { val: fmtNum(data.months_active) + ' мес.', label: 'Период активности' },
    { val: ((data.avg_compliance || 0) * 100).toFixed(0) + '%', label: 'Соблюдение норм' },
    { val: (data.stability || 0).toFixed(1), label: 'Индекс стабильности' },
  ].map(s => `
    <div class="stat-item">
      <div class="stat-item-label">${s.label}</div>
      <div class="stat-item-val">${s.val}</div>
    </div>
  `).join('');

  // SHAP bars
  renderShapBars('shap-bars-modal', data.shap_values);

  // History
  document.getElementById('modal-history').innerHTML = (data.history || []).map(h => `
    <tr>
      <td>${h.date}</td>
      <td style="font-size:11px">${h.direction.replace('Субсидирование в ', '').replace('Субсидирование ', '')}</td>
      <td style="font-size:11px;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${h.subsidy_name}">${h.subsidy_name}</td>
      <td><span class="status-badge ${statusClass(h.status)}">${h.status}</span></td>
      <td style="font-weight:600;color:var(--accent-blue)">${fmtMoney(h.amount)}</td>
    </tr>
  `).join('');
}

async function loadGrokExplanation(id) {
  const el = document.getElementById('grok-text-modal');
  el.innerHTML = `<div class="grok-loading">✨ AI анализирует... подождите...</div>`;
  try {
    const res = await fetch(API + `/api/explain/${id}`).then(r => r.json());
    // Simple formatter for better look
    const html = res.explanation
      .replace(/\n/g, '<br>')
      .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
    el.innerHTML = `<div class="grok-full-text">${html}</div>`;
  } catch (e) {
    el.innerHTML = '<div style="color:red">Не удалось получить объяснение.</div>';
  }
}

function closeModal() {
  document.getElementById('modal-overlay').style.display = 'none';
  document.getElementById('producer-modal').style.display = 'none';
  currentProducerId = null;
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

// ─── SHAP bars renderer ─────────────────────────────────────────────────────
function renderShapBars(containerId, shapValues) {
  const el = document.getElementById(containerId);
  if (!el || !shapValues || Object.keys(shapValues).length === 0) {
    if (el) el.innerHTML = '<div style="color:var(--text-muted);font-size:12px">SHAP-данные недоступны</div>';
    return;
  }

  const entries = Object.entries(shapValues)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
    .slice(0, 7);

  const maxAbs = Math.max(...entries.map(([, v]) => Math.abs(v)), 0.0001);

  el.innerHTML = entries.map(([name, val]) => {
    const pct = Math.abs(val) / maxAbs * 100;
    const pos = val >= 0;
    const cls = pos ? 'positive' : 'negative';
    const sign = pos ? '+' : '';
    return `
      <div class="shap-item">
        <div class="shap-name" title="${name}">${name}</div>
        <div class="shap-track">
          <div class="shap-fill ${cls}" style="width:${pct}%"></div>
        </div>
        <span class="shap-val ${cls}">${sign}${val.toFixed(3)}</span>
      </div>`;
  }).join('');
}

// ─── New Application Scoring ─────────────────────────────────────────────────
async function scoreNewApplication(e) {
  e.preventDefault();
  const btn = document.getElementById('score-btn');
  btn.disabled = true;
  btn.innerHTML = '<span>⏳ Расчёт...</span>';

  const body = {
    region: document.getElementById('na-region').value || null,
    direction: document.getElementById('na-direction').value || null,
    norm: parseFloat(document.getElementById('na-norm').value) || 10000,
    amount: parseFloat(document.getElementById('na-amount').value) || 0,
    total_applications: parseInt(document.getElementById('na-total-apps').value) || 1,
    success_rate: (parseFloat(document.getElementById('na-success').value) || 70) / 100,
  };

  try {
    const res = await fetch(API + '/api/score-new', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then(r => r.json());

    showScoreResult(res, body);

    // Get Grok explanation
    document.getElementById('grok-text-new').innerHTML =
      `<div class="grok-loading">✨ AI готовит объяснение...</div>`;
    try {
      const grokBody = { ...body, score: res.score, shap_text: res.shap_text };
      const grokRes = await fetch(API + '/api/explain-custom', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(grokBody),
      }).then(r => r.json());

      const html = grokRes.explanation
        .replace(/\n/g, '<br>')
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
      document.getElementById('grok-text-new').innerHTML = `<div class="grok-full-text">${html}</div>`;
    } catch {
      document.getElementById('grok-text-new').textContent = 'Объяснение временно недоступно.';
    }

  } catch (err) {
    alert('Ошибка при расчёте: ' + err.message);
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<span>🤖 Рассчитать балл</span>';
  }
}

function showScoreResult(res, params) {
  const card = document.getElementById('result-card');
  card.style.display = 'block';

  // Animate gauge
  const score = res.score;
  const arc = document.getElementById('gauge-arc');
  const circumference = 251.2;
  const offset = circumference - (score / 100) * circumference;
  arc.style.transition = 'stroke-dashoffset 1s ease';
  arc.style.strokeDashoffset = offset;
  document.getElementById('gauge-score').textContent = score.toFixed(0);
  document.getElementById('gauge-label').textContent = '/ 100';

  // Recommendation badge
  const badge = document.getElementById('rec-badge');
  badge.textContent = res.recommendation || res.score_label_ru + ' приоритет';
  const cls = scoreClass(score);
  badge.style.background =
    cls === 'excellent' ? 'rgba(6,182,212,0.15)' :
      cls === 'high' ? 'rgba(16,185,129,0.15)' :
        cls === 'medium' ? 'rgba(245,158,11,0.15)' :
          'rgba(239,68,68,0.12)';
  badge.style.color =
    cls === 'excellent' ? '#22d3ee' :
      cls === 'high' ? '#34d399' :
        cls === 'medium' ? '#fbbf24' :
          '#f87171';
  badge.style.borderColor = badge.style.background.replace('0.15', '0.35').replace('0.12', '0.25');

  // SHAP bars
  renderShapBars('shap-bars-new', res.shap_values);

  // Reset Grok
  document.getElementById('grok-text-new').innerHTML =
    `<div class="grok-loading">✨ AI готовит объяснение...</div>`;
  document.getElementById('grok-section-new').style.display = 'block';
}

// ─── Analytics ───────────────────────────────────────────────────────────────
async function initAnalytics() {
  chartsInitialized.analytics = true;

  // Regions horizontal bar
  const regData = await fetch(API + '/api/charts/regions').then(r => r.json());
  const maxRegAmt = Math.max(...regData.map(r => r.total_amount), 1);

  new Chart(document.getElementById('chart-regions-bar'), {
    type: 'bar',
    data: {
      labels: regData.map(r => r.name),
      datasets: [{
        label: 'Объём субсидий (тенге)',
        data: regData.map(r => r.total_amount),
        backgroundColor: regData.map(r => getHeatColor(r.total_amount, maxRegAmt, 0.9)),
        borderRadius: 5,
        borderSkipped: false,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      indexAxis: 'y',
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: ctx => ' ' + fmtMoney(ctx.parsed.x) } }
      },
      scales: {
        x: {
          grid: { color: 'rgba(255,255,255,0.04)' },
          ticks: { callback: v => (v / 1e9).toFixed(1) + 'B ₸', font: { size: 10 } }
        },
        y: { grid: { display: false }, ticks: { font: { size: 10 } } },
      },
    },
  });

  // Score distribution histogram (Premium Redesign)
  const scoreData = await fetch(API + '/api/applicants?per_page=100&sort_by=final_score&sort_dir=desc')
    .then(r => r.json());

  const bucketCounts = new Array(10).fill(0);
  scoreData.data.forEach(p => {
    const idx = Math.min(Math.floor(p.score / 10), 9);
    bucketCounts[idx]++;
  });

  const ctxDist = document.getElementById('chart-score-dist').getContext('2d');

  // Custom Gradient (Heatmap)
  const gradient = ctxDist.createLinearGradient(0, 300, 0, 0);
  gradient.addColorStop(0, '#E2E8F0');  // Low (Slate Gray)
  gradient.addColorStop(0.4, '#F59E0B'); // Medium (Amber)
  gradient.addColorStop(0.8, '#C6FF00'); // High (Lime)

  new Chart(ctxDist, {
    type: 'bar',
    data: {
      labels: ['0-10', '10-20', '20-30', '30-40', '40-50', '50-60', '60-70', '70-80', '80-90', '90-100'],
      datasets: [{
        data: bucketCounts,
        backgroundColor: gradient,
        borderRadius: 8,
        borderSkipped: false,
        hoverBackgroundColor: '#000',
        barPercentage: 0.8,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#000',
          titleFont: { size: 12, weight: 'bold' },
          padding: 12,
          displayColors: false,
          callbacks: {
            label: (ctx) => `Производителей: ${ctx.raw} (${((ctx.raw / scoreData.data.length) * 100).toFixed(0)}%)`
          }
        }
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: '#64748b', font: { size: 9, weight: '600' } }
        },
        y: {
          beginAtZero: true,
          grid: { color: 'rgba(0,0,0,0.03)', drawTicks: false },
          ticks: { color: '#64748b', font: { size: 10 } }
        }
      },
      animation: {
        duration: 1200,
        easing: 'easeOutQuart'
      }
    }
  });
}

// ─── Init ─────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', async () => {
  await loadFilters();
  initOverview();
});
