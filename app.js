const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const state = {
  page: 'overview',
  renderId: 0,
  metricHistory: [],
  memoryHistory: [],
  networkHistory: [],
  historyRange: localStorage.getItem('kyzko-history-range') || '5m',
  live: null,
  lastMetrics: null,
  lastNetwork: null,
  processSnapshot: null,
  processSnapshotAt: 0,
  connFilters: { protocol: '', state: '', process: '', destination: '' },
  polling: null,
  chatRecipient: '__group__',
  chatAfterId: 0,
  chatRequestActive: false,
  chatErrorShown: false,
  chatTypingTimer: null,
  chatTypingRecipient: null,
  chatTypingErrorShown: false,
  auditEvents: []
};

const icons = {
  cpu: '<rect x="4" y="4" width="16" height="16" rx="3"/><rect x="8" y="8" width="8" height="8" rx="1"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/>',
  memory: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10v4M11 10v4M15 10v4M19 10v4M7 2v4M12 2v4M17 2v4M7 18v4M12 18v4M17 18v4"/>',
  disk: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7"/>',
  network: '<path d="M4 5h6v5H4zM14 14h6v5h-6zM10 7h5v9h-5M4 16h6"/>',
  server: '<rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7h.01M7 17h.01M11 7h7M11 17h7"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  temp: '<path d="M10 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0Z"/><path d="M12 9v7"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  box: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9Z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M13 15h4"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18"/>',
  docker: '<path d="M8 7V5M12 7V3M16 7V5M3 11h17c-1 6-5 8-10 8H7c-4 0-5-4-4-8Z"/><path d="M7 11V9h3v2M11 11V9h3v2M15 11V9h3v2"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
  activity: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="2"/><path d="M2 20h20M9 20v-4h6v4"/>',
  phone: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v5M14 11v5"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9Z"/>',
  like: '<path d="M7 10v12M14 5l-1 5h6a2 2 0 0 1 2 2l-1 7a2 2 0 0 1-2 2H7V10l4-7a2 2 0 0 1 3 2Z"/><path d="M3 10h4v12H3z"/>',
  heart: '<path d="M20.8 8.8c0 5.5-8.8 11-8.8 11s-8.8-5.5-8.8-11A4.8 4.8 0 0 1 12 6.2a4.8 4.8 0 0 1 8.8 2.6Z"/>'
};

const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name] || icons.box}</svg>`;

const pageTitles = {
  overview: ['СИСТЕМА', 'Обзор'],
  server: ['СИСТЕМА', 'Сервер'],
  network: ['СОЕДИНЕНИЯ', 'Сеть'],
  storage: ['ХРАНИЛИЩЕ', 'Диски'],
  deploy: ['ПЛАТФОРМА', 'Проекты'],
  applications: ['ПРОГРАММЫ', 'Приложения'],
  services: ['СИСТЕМА', 'Службы'],
  admin: ['ДОСТУП', 'Администрирование'],
  chat: ['ОБЩЕНИЕ', 'Обмен'],
  settings: ['ПАНЕЛЬ', 'Настройки']
};

function dateLabel() {
  const now = new Date();
  return now.toLocaleDateString('ru-RU', { weekday: 'long', day: '2-digit', month: 'long', year: 'numeric' });
}

function fmtParts(bytes) {
  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
  let value = Number(bytes) || 0;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  const decimals = index === 0 || value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return [value.toFixed(decimals), units[index]];
}

function fmtBytes(bytes) {
  return fmtParts(bytes).join(' ');
}

function fmtUptime(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days > 0) return `${days} д ${hours} ч`;
  if (hours > 0) return `${hours} ч ${minutes} мин`;
  return `${minutes} мин`;
}

function escapeHTML(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  })[character]);
}

function rateLabel(bytesPerSecond) {
  return bytesPerSecond == null ? 'Сбор данных' : `${fmtBytes(bytesPerSecond)}/с`;
}

function bitRateLabel(bitsPerSecond) {
  if (bitsPerSecond == null) return 'Сбор данных';
  const units = ['бит/с', 'Кбит/с', 'Мбит/с', 'Гбит/с'];
  let value = Number(bitsPerSecond) || 0;
  let index = 0;
  while (value >= 1000 && index < units.length - 1) {
    value /= 1000;
    index += 1;
  }
  const decimals = index === 0 || value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${value.toFixed(decimals)} ${units[index]}`;
}

function packetRateLabel(packetsPerSecond) {
  if (packetsPerSecond == null) return 'Сбор данных';
  const value = Number(packetsPerSecond) || 0;
  if (value >= 1000) return `${(value / 1000).toFixed(1)}k пкт/с`;
  return `${value.toFixed(value >= 10 ? 0 : 1)} пкт/с`;
}

function fmtPackets(count) {
  const value = Number(count) || 0;
  return value.toLocaleString('ru-RU');
}

function connectionStateLabel(value) {
  const labels = {
    ESTABLISHED: 'Установлено',
    LISTEN: 'Ожидание соединения',
    TIME_WAIT: 'Завершается',
    CLOSE_WAIT: 'Закрывается',
    NONE: 'Без состояния'
  };
  return labels[value] || value;
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { credentials: 'same-origin', ...options });
  } catch {
    throw new Error('Не удалось связаться с сервером панели');
  }
  if (response.status === 401) {
    showLogin();
    throw new Error('unauthorized');
  }
  if (!response.ok) {
    let detail = `Ошибка API: ${response.status}`;
    try {
      const body = await response.json();
      if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : detail;
    } catch {}
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

let currentUser = null;
let currentRole = 'user';
let currentAvatar = '/kyzo.jpg';

function metricCard(label, value, unit, iconName, progress, detail) {
  const width = Math.min(100, Math.max(0, Number(progress) || 0));
  return `<article class="card metric-card">
    <div class="metric-top"><div class="metric-label"><span class="metric-icon">${icon(iconName)}</span>${label}</div></div>
    <div class="metric-value"><strong>${value}</strong><span>${unit}</span></div>
    <div class="progress"><i style="width:${width}%"></i></div>
    <div class="metric-footer"><span>${detail}</span><span>${width}%</span></div>
  </article>`;
}

function chartPoints(values, maxValue, width = 605, height = 170) {
  if (values.length < 2) return '';
  const gap = width / (values.length - 1);
  return values.map((value, index) => {
    const x = index * gap;
    const y = height - (Math.max(0, value) / Math.max(1, maxValue)) * height;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
}

function historyRangeButtons(active) {
  return ['5m', '1h', '24h'].map(range => {
    const labels = { '5m': '5 мин', '1h': '1 час', '24h': '24 часа' };
    return `<button class="theme-option ${active === range ? 'selected' : ''}" data-history-range="${range}">${labels[range]}</button>`;
  }).join('');
}

function historyChart(title, subtitle, values, maxValue = 100, unit = '%') {
  const line = chartPoints(values, maxValue);
  const area = line ? `0,175 ${line} 605,175` : '';
  return `<article class="card chart-card">
    <div class="card-header"><div class="card-title"><div><h3>${title}</h3><span>${subtitle}</span></div></div><div class="chart-unit">${unit}</div></div>
    <div class="chart-wrap"><svg viewBox="0 0 605 190" preserveAspectRatio="none">
      <defs><linearGradient id="areaGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--accent)" stop-opacity=".18"/><stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>
      ${[0,1,2,3].map(index => `<line class="grid-line" x1="0" y1="${index * 55 + 8}" x2="605" y2="${index * 55 + 8}"/>`).join('')}
      ${line ? `<polygon class="chart-area" points="${area}"/><polyline class="chart-line" points="${line}"/>` : ''}
    </svg></div>
    ${values.length < 2 ? '<div class="chart-note">История ещё накапливается</div>' : ''}
  </article>`;
}

function cpuChart(historyPoints) {
  const values = historyPoints
    ? historyPoints.map(item => Number(item.cpu) || 0)
    : state.metricHistory.map(item => item.cpu);
  const labels = { '5m': 'последние 5 минут', '1h': 'последний час', '24h': 'последние 24 часа' };
  return historyChart('Загрузка процессора', `SQLite · ${labels[state.historyRange] || 'live'}`, values, 100, '%');
}

function coreBars(perCore) {
  if (!perCore || !perCore.length) return '<p class="muted-copy">Данные по ядрам недоступны</p>';
  return `<div class="core-grid">${perCore.map((value, index) => {
    const width = Math.min(100, Math.max(0, Number(value) || 0));
    return `<div class="core-row"><span>CPU${index}</span><div class="progress"><i style="width:${width}%"></i></div><strong>${Math.round(width)}%</strong></div>`;
  }).join('')}</div>`;
}

function networkChart() {
  const incoming = chartPoints(state.networkHistory.map(item => item.received), Math.max(1, ...state.networkHistory.map(item => item.received), ...state.networkHistory.map(item => item.sent)));
  const outgoing = chartPoints(state.networkHistory.map(item => item.sent), Math.max(1, ...state.networkHistory.map(item => item.received), ...state.networkHistory.map(item => item.sent)));
  return `<article class="card chart-card compact">
    <div class="card-header"><div class="card-title"><div><h3>Передача данных</h3><span>Фактические счётчики интерфейсов</span></div></div><div class="network-legend"><span class="legend-item"><i></i>Приём</span><span class="legend-item out"><i></i>Отправка</span></div></div>
    <div class="chart-wrap"><svg viewBox="0 0 605 190" preserveAspectRatio="none">
      ${[0,1,2,3].map(index => `<line class="grid-line" x1="0" y1="${index * 55 + 8}" x2="605" y2="${index * 55 + 8}"/>`).join('')}
      ${incoming ? `<polyline class="chart-line" points="${incoming}"/><polyline class="chart-line secondary" points="${outgoing}"/>` : ''}
    </svg></div>
    ${!incoming ? '<div class="chart-note">Сбор статистики начнётся после следующего опроса</div>' : ''}
  </article>`;
}

function memoryChart(historyPoints) {
  const values = historyPoints
    ? historyPoints.map(item => Number(item.ram) || 0)
    : state.memoryHistory.map(item => item.ram);
  return historyChart('Использование памяти', 'ОЗУ с хоста', values, 100, '%');
}

async function loadHistory(fields) {
  try {
    return await api(`/api/metrics/history?range=${encodeURIComponent(state.historyRange)}&fields=${encodeURIComponent(fields)}`);
  } catch {
    return { points: [] };
  }
}

async function loadProcessSnapshot(force = false) {
  if (!force && state.processSnapshot && Date.now() - state.processSnapshotAt < 30_000) {
    return state.processSnapshot;
  }
  try {
    state.processSnapshot = await api('/api/processes?limit=100');
  } catch (error) {
    state.processSnapshot = {
      available: false,
      error: error.message,
      processes: [],
      total: 0,
      collected_at: Date.now() / 1000
    };
  }
  state.processSnapshotAt = Date.now();
  return state.processSnapshot;
}

async function overview() {
  const [m, n, hist] = await Promise.all([
    api('/api/metrics'),
    api('/api/network'),
    loadHistory('cpu,ram,net_rx,net_tx,disk_read,disk_write')
  ]);
  state.lastMetrics = m;
  state.lastNetwork = n;
  recordMetrics(m);
  recordNetworkHistory(n);
  const [ramUsed, ramUnit] = fmtParts(m.ram.used);
  const [swapUsed, swapUnit] = fmtParts(m.swap.used);
  const [diskUsed, diskUnit] = fmtParts(m.disk.used);
  const cpu = Math.round(m.cpu_percent);
  const temp = m.temp == null ? null : Math.round(m.temp);
  const freq = m.cpu_freq ? `${(m.cpu_freq / 1000).toFixed(2)} GHz` : '—';
  const diskIo = m.disk_io || {};
  const topProcesses = m.top_cpu || [];
  const processRows = topProcesses.length ? topProcesses.map(item => `<tr>
    <td><strong>${escapeHTML(item.name)}</strong><div class="cell-sub">pid ${item.pid || '—'}</div></td>
    <td>${escapeHTML(item.user || 'Неизвестно')}</td>
    <td>${Number(item.cpu_percent || 0).toFixed(1)}%</td>
    <td>${Number(item.memory_percent || 0).toFixed(1)}%</td>
  </tr>`).join('') : '<tr><td colspan="4">Нет доступных данных</td></tr>';
  const points = hist.points || [];
  const netMax = Math.max(1, ...points.map(item => Math.max(Number(item.net_rx) || 0, Number(item.net_tx) || 0)), ...state.networkHistory.map(item => Math.max(item.received || 0, item.sent || 0)));
  const incoming = chartPoints(points.length ? points.map(item => Number(item.net_rx) || 0) : state.networkHistory.map(item => item.received), netMax);
  const outgoing = chartPoints(points.length ? points.map(item => Number(item.net_tx) || 0) : state.networkHistory.map(item => item.sent), netMax);
  return `<section>
    <div class="page-heading"><div><h2>Сервер</h2><p>Показатели сервера</p></div><div class="theme-choice">${historyRangeButtons(state.historyRange)}</div></div>
    <div class="metrics-grid">
      ${metricCard('Процессор', cpu, '%', 'cpu', cpu, `${m.cpu_count} логических ядер · ${freq}`)}
      ${metricCard('Оперативная память', ramUsed, ramUnit, 'memory', Math.round(m.ram.percent), `из ${fmtBytes(m.ram.total)}`)}
      ${metricCard('Файл подкачки', swapUsed, swapUnit, 'memory', Math.round(m.swap.percent), `из ${fmtBytes(m.swap.total)}`)}
      ${metricCard('Корневой раздел', diskUsed, diskUnit, 'disk', Math.round(m.disk.percent), `из ${fmtBytes(m.disk.total)}`)}
    </div>
    <div class="chart-grid">${cpuChart(points)}${memoryChart(points)}
      <article class="card chart-card compact">
        <div class="card-header"><div class="card-title"><div><h3>Передача данных</h3><span>Основной интерфейс</span></div></div><div class="network-legend"><span class="legend-item"><i></i>Приём</span><span class="legend-item out"><i></i>Отправка</span></div></div>
        <div class="chart-wrap"><svg viewBox="0 0 605 190" preserveAspectRatio="none">
          ${[0,1,2,3].map(index => `<line class="grid-line" x1="0" y1="${index * 55 + 8}" x2="605" y2="${index * 55 + 8}"/>`).join('')}
          ${incoming ? `<polyline class="chart-line" points="${incoming}"/><polyline class="chart-line secondary" points="${outgoing}"/>` : ''}
        </svg></div>
        ${!incoming ? '<div class="chart-note">История сети ещё пуста</div>' : ''}
      </article>
    </div>
    <div class="bottom-grid">
      <article class="card small-card"><div class="card-header"><div class="card-title"><div><h3>Время работы</h3></div></div></div><div class="plain-value">${fmtUptime(m.uptime)}</div></article>
      <article class="card small-card"><div class="card-header"><div class="card-title"><div><h3>Температура процессора</h3></div></div></div><div class="plain-value">${temp == null ? 'Нет датчика' : `${temp} °C`}</div></article>
      <article class="card small-card"><div class="card-header"><div class="card-title"><div><h3>Дисковые операции</h3></div></div></div><div class="mini-stats"><div class="mini-stat"><span>Чтение</span><strong>${rateLabel(diskIo.read_bytes_rate)}</strong></div><div class="mini-stat"><span>Запись</span><strong>${rateLabel(diskIo.write_bytes_rate)}</strong></div></div></article>
      <article class="card small-card"><div class="card-header"><div class="card-title"><div><h3>Сетевые пакеты</h3></div></div></div><div class="mini-stats"><div class="mini-stat"><span>Приём</span><strong>${packetRateLabel(n.primary?.receive_packets_rate)}</strong></div><div class="mini-stat"><span>Отправка</span><strong>${packetRateLabel(n.primary?.send_packets_rate)}</strong></div></div></article>
    </div>
    <article class="card table-card mt"><div class="table-heading"><h3>Активные процессы</h3><span>Текущая нагрузка · данные ядра Linux</span></div>
      <table class="table"><thead><tr><th>Процесс</th><th>Пользователь</th><th>CPU</th><th>Память</th></tr></thead><tbody>${processRows}</tbody></table>
    </article>
  </section>`;
}

async function server() {
  const [s, m, hist, processData] = await Promise.all([
    api('/api/system'),
    api('/api/metrics'),
    loadHistory('cpu,ram'),
    loadProcessSnapshot()
  ]);
  state.lastMetrics = m;
  recordMetrics(m);
  const temp = m.temp == null ? 'Нет датчика' : `${Math.round(m.temp)} °C`;
  const freq = s.cpu_freq ? `${(s.cpu_freq / 1000).toFixed(2)} GHz` : '—';
  const times = m.cpu_times || {};
  const diskIo = m.disk_io || {};
  const runningProcesses = processData.processes || [];
  const processRows = runningProcesses.length ? runningProcesses.map(item => `<tr>
    <td><strong>${escapeHTML(item.name)}</strong><div class="cell-sub">pid ${item.pid ?? '—'}</div></td>
    <td>${escapeHTML(item.user || 'Неизвестно')}</td>
    <td>${Number(item.cpu_percent || 0).toFixed(1)}%</td>
    <td>${Number(item.memory_percent || 0).toFixed(1)}%</td>
    <td>${item.started_at ? new Date(item.started_at * 1000).toLocaleString('ru-RU') : '—'}</td>
  </tr>`).join('') : '<tr><td colspan="5">Нет данных</td></tr>';
  return `<section><div class="page-heading"><div><h2>Сведения о сервере</h2><p>Показания текущего хоста</p></div><div class="theme-choice">${historyRangeButtons(state.historyRange)}</div></div>
  <div class="detail-grid">
    <article class="card info-card"><h3>Система</h3><div class="info-list"><div class="info-row"><span>Имя узла</span><strong>${escapeHTML(s.hostname)}</strong></div><div class="info-row"><span>Операционная система</span><strong>${escapeHTML(s.os)}</strong></div><div class="info-row"><span>Ядро</span><strong>${escapeHTML(s.kernel)}</strong></div><div class="info-row"><span>Архитектура</span><strong>${escapeHTML(s.arch)}</strong></div></div></article>
    <article class="card info-card"><h3>Процессор</h3><div class="info-list"><div class="info-row"><span>Модель</span><strong>${escapeHTML(s.cpu_model)}</strong></div><div class="info-row"><span>Логические ядра</span><strong>${s.cpu_cores}</strong></div><div class="info-row"><span>Частота</span><strong>${freq}</strong></div><div class="info-row"><span>Температура</span><strong>${temp}</strong></div></div></article>
    <article class="card info-card"><h3>Время процессора</h3><div class="info-list">
      <div class="info-row"><span>Пользовательские процессы</span><strong>${times.user == null ? '—' : `${times.user.toFixed(1)}%`}</strong></div>
      <div class="info-row"><span>Система</span><strong>${times.system == null ? '—' : `${times.system.toFixed(1)}%`}</strong></div>
      <div class="info-row"><span>Простой</span><strong>${times.idle == null ? '—' : `${times.idle.toFixed(1)}%`}</strong></div>
      <div class="info-row"><span>Ожидание ввода-вывода</span><strong>${times.iowait == null ? '—' : `${times.iowait.toFixed(1)}%`}</strong></div>
    </div></article>
    <article class="card info-card"><h3>Ядра</h3>${coreBars(m.cpu_per_core)}</article>
    ${cpuChart(hist.points || [])}
    <article class="card info-card"><h3>Дисковые операции</h3><div class="info-list">
      <div class="info-row"><span>Чтение</span><strong>${rateLabel(diskIo.read_bytes_rate)}</strong></div>
      <div class="info-row"><span>Запись</span><strong>${rateLabel(diskIo.write_bytes_rate)}</strong></div>
      <div class="info-row"><span>Чтение операций</span><strong>${diskIo.read_count_rate == null ? 'Сбор данных' : `${diskIo.read_count_rate.toFixed(1)}/с`}</strong></div>
      <div class="info-row"><span>Запись операций</span><strong>${diskIo.write_count_rate == null ? 'Сбор данных' : `${diskIo.write_count_rate.toFixed(1)}/с`}</strong></div>
      ${diskIo.error ? `<div class="data-warning">${escapeHTML(diskIo.error)}</div>` : ''}
    </div></article>
    <article class="card table-card full"><div class="table-heading"><h3>Запущенные процессы</h3><span>${processData.available === false ? escapeHTML(processData.error || 'Недоступно') : `${processData.total || runningProcesses.length} процессов · снимок ${new Date(processData.collected_at * 1000).toLocaleTimeString('ru-RU')}`}</span><button class="ghost-button" id="refreshProcesses">Обновить</button></div>
      <table class="table"><thead><tr><th>Процесс</th><th>Пользователь</th><th>CPU</th><th>Память</th><th>Запущен</th></tr></thead><tbody>${processRows}</tbody></table>
    </article>
  </div></section>`;
}

async function network() {
  const data = await api('/api/network');
  recordNetworkHistory(data);
  const tailscale = data.tailscale || {};
  const interfaces = data.interfaces || [];
  const primary = data.primary || {};
  const totals = data.totals || {};
  const connections = data.connections || {};
  const gateway = data.gateway;
  const dns = data.dns || {};
  const interfaceRows = interfaces.length ? interfaces.map(item => {
    const ipv4 = (item.ipv4 || []).map(escapeHTML).join('<br>');
    const ipv6 = (item.ipv6 || []).slice(0, 2).map(escapeHTML).join('<br>');
    const addressBlock = [ipv4, ipv6].filter(Boolean).join('<br>') || (item.addresses || []).map(escapeHTML).join('<br>') || '—';
    return `<tr>
    <td><strong>${escapeHTML(item.name)}</strong><div class="cell-sub">${item.mac ? escapeHTML(item.mac) : 'MAC недоступен'}${item.mtu ? ` · MTU ${item.mtu}` : ''}</div></td>
    <td>${addressBlock}</td>
    <td>${fmtBytes(item.received_bytes)}<div class="cell-sub">${fmtPackets(item.received_packets)} пкт</div></td>
    <td>${fmtBytes(item.sent_bytes)}<div class="cell-sub">${fmtPackets(item.sent_packets)} пкт</div></td>
    <td>${rateLabel(item.receive_rate)} ↓ · ${packetRateLabel(item.receive_packets_rate)}<br>${rateLabel(item.send_rate)} ↑ · ${packetRateLabel(item.send_packets_rate)}<div class="cell-sub">${bitRateLabel(item.receive_bits_rate)} ↓ · ${bitRateLabel(item.send_bits_rate)} ↑</div></td>
    <td>${item.is_up ? 'Активен' : 'Неактивен'}${item.virtual ? '<div class="cell-sub">Виртуальный</div>' : ''}</td>
  </tr>`;
  }).join('') : '<tr><td colspan="6">Сетевые интерфейсы не найдены</td></tr>';
  const self = tailscale.self;
  const peers = tailscale.peers || [];
  const peerCards = peers.length ? peers.map(peer => `<div class="device-card">
    <span class="device-avatar">${icon('server')}</span>
    <div class="device-info"><strong>${escapeHTML(peer.name)}</strong><span>${(peer.ips || []).map(escapeHTML).join(' · ') || 'IP не указан'}</span></div>
    <span class="plain-state">${peer.online == null ? 'Нет данных' : (peer.online ? 'В сети' : 'Не в сети')}</span>
  </div>`).join('') : `<p class="muted-copy">${escapeHTML(tailscale.error || 'Подключённых устройств нет')}</p>`;
  const backendStates = { Running: 'Работает', Stopped: 'Остановлен', NeedsLogin: 'Требуется вход', NoState: 'Нет состояния' };
  const tsState = tailscale.available ? (backendStates[tailscale.backend_state] || 'Подключено') : 'Недоступно';
  const collected = data.collected_at ? new Date(data.collected_at * 1000).toLocaleTimeString('ru-RU') : '—';
  return `<section><div class="page-heading"><div><h2>Сеть</h2><p>Реальные счётчики этого хоста · обновлено ${escapeHTML(collected)}</p></div></div>
  <div class="metrics-grid mb">
    <article class="card metric-card net-stat"><div class="metric-label">Приём (primary)</div><div class="metric-value"><strong>${rateLabel(primary.receive_rate)}</strong></div><div class="metric-footer"><span>${packetRateLabel(primary.receive_packets_rate)}</span><span>${bitRateLabel(primary.receive_bits_rate)}</span></div></article>
    <article class="card metric-card net-stat"><div class="metric-label">Отправка (primary)</div><div class="metric-value"><strong>${rateLabel(primary.send_rate)}</strong></div><div class="metric-footer"><span>${packetRateLabel(primary.send_packets_rate)}</span><span>${bitRateLabel(primary.send_bits_rate)}</span></div></article>
    <article class="card metric-card net-stat"><div class="metric-label">Соединения</div><div class="metric-value"><strong>${connections.available === false ? '—' : fmtPackets(connections.total || 0)}</strong></div><div class="metric-footer"><span>TCP ${fmtPackets(connections.tcp || 0)} · UDP ${fmtPackets(connections.udp || 0)}</span><span>EST ${fmtPackets(connections.established || 0)}</span></div></article>
    <article class="card metric-card net-stat"><div class="metric-label">Пакеты всего</div><div class="metric-value"><strong>${fmtPackets((totals.received_packets || 0) + (totals.sent_packets || 0))}</strong></div><div class="metric-footer"><span>↓ ${fmtPackets(totals.received_packets || 0)}</span><span>↑ ${fmtPackets(totals.sent_packets || 0)}</span></div></article>
  </div>
  <div class="network-layout">
    <div>
      ${networkChart()}
      <article class="card table-card mt"><div class="table-heading"><h3>Интерфейсы</h3><span>IP · пакеты · throughput с /proc</span></div><table class="table"><thead><tr><th>Интерфейс</th><th>IP</th><th>Получено</th><th>Отправлено</th><th>Скорость / пкт/с</th><th>Состояние</th></tr></thead><tbody>${interfaceRows}</tbody></table></article>
    </div>
    <div>
      <article class="card info-card mb"><h3>Маршрутизация</h3><div class="info-list">
        <div class="info-row"><span>Имя узла</span><strong>${escapeHTML(data.hostname || '—')}</strong></div>
        <div class="info-row"><span>IP сервера</span><strong>${escapeHTML(data.host_ip || 'Не определён')}</strong></div>
        <div class="info-row"><span>Gateway</span><strong>${gateway ? `${escapeHTML(gateway.gateway)} <span class="cell-sub">через ${escapeHTML(gateway.interface)}</span>` : 'Не найден'}</strong></div>
        <div class="info-row"><span>DNS</span><strong>${(dns.nameservers || []).length ? dns.nameservers.map(escapeHTML).join('<br>') : 'Не задан'}</strong></div>
        ${(dns.search || []).length ? `<div class="info-row"><span>Search</span><strong>${dns.search.map(escapeHTML).join(' ')}</strong></div>` : ''}
      </div></article>
      <article class="card info-card mb"><h3>Tailscale</h3><div class="info-list">
        <div class="info-row"><span>Состояние</span><strong>${escapeHTML(tsState)}</strong></div>
        <div class="info-row"><span>Адреса сервера</span><strong>${self ? (self.ips || []).map(escapeHTML).join('<br>') || '—' : '—'}</strong></div>
        ${tailscale.error ? `<div class="data-warning">${escapeHTML(tailscale.error)}</div>` : ''}
      </div></article>
      <article class="card info-card"><h3>Устройства Tailnet</h3><div class="device-grid mt">${peerCards}</div></article>
    </div>
  </div>
  ${await connectionsExplorer()}
  </section>`;
}

async function connectionsExplorer() {
  const filters = state.connFilters;
  const params = new URLSearchParams({ limit: '200' });
  if (filters.protocol) params.set('protocol', filters.protocol);
  if (filters.state) params.set('state', filters.state);
  if (filters.process) params.set('process', filters.process);
  if (filters.destination) params.set('destination', filters.destination);
  let data;
  try {
    data = await api(`/api/network/connections?${params}`);
  } catch (error) {
      return `<article class="card table-card mt"><div class="table-heading"><h3>Сетевые соединения</h3></div><div class="data-warning">${escapeHTML(error.message)}</div></article>`;
  }
  const rows = (data.connections || []).map(item => `<tr>
    <td>${escapeHTML((item.protocol || '').toUpperCase())}</td>
    <td>${escapeHTML(connectionStateLabel(item.state || ''))}</td>
    <td>${escapeHTML(item.source_address || '—')}${item.source_port != null ? `:${item.source_port}` : ''}</td>
    <td>${escapeHTML(item.destination_address || '—')}${item.destination_port != null ? `:${item.destination_port}` : ''}</td>
    <td>${escapeHTML(item.process || 'Не определён')}<div class="cell-sub">${item.pid != null ? `pid ${item.pid}` : 'pid —'}</div></td>
  </tr>`).join('') || '<tr><td colspan="5">Соединения не найдены</td></tr>';
  return `<article class="card table-card mt">
    <div class="table-heading"><div><h3>Сетевые соединения</h3><span>Процессы, видимые панели · без перехвата трафика</span></div><span>${data.available === false ? escapeHTML(data.error || 'Недоступно') : `${(data.connections || []).length}${data.truncated ? '+' : ''} записей`}</span></div>
    <div class="toolbar">
      <label class="filter-field">Протокол
        <select id="connProtocol">
          <option value="">Все</option>
          <option value="tcp" ${filters.protocol === 'tcp' ? 'selected' : ''}>TCP</option>
          <option value="udp" ${filters.protocol === 'udp' ? 'selected' : ''}>UDP</option>
        </select>
      </label>
      <label class="filter-field">Состояние
        <select id="connState">
          <option value="">Все</option>
          ${['ESTABLISHED', 'LISTEN', 'TIME_WAIT', 'CLOSE_WAIT', 'NONE'].map(value =>
            `<option value="${value}" ${filters.state === value ? 'selected' : ''}>${connectionStateLabel(value)}</option>`
          ).join('')}
        </select>
      </label>
      <label class="search">${icon('search')}<input id="connProcess" type="search" placeholder="Процесс / PID" value="${escapeHTML(filters.process)}"></label>
      <label class="search">${icon('globe')}<input id="connDestination" type="search" placeholder="IP / порт назначения" value="${escapeHTML(filters.destination)}"></label>
      <button class="ghost-button" id="connApply">Применить</button>
    </div>
    <table class="table"><thead><tr><th>Протокол</th><th>Состояние</th><th>Локальный адрес</th><th>Удалённый адрес</th><th>Процесс</th></tr></thead><tbody>${rows}</tbody></table>
  </article>`;
}

async function storage() {
  const { volumes } = await api('/api/storage');
  return `<section><div class="page-heading"><div><h2>Диски и разделы</h2><p>Подключённые файловые системы</p></div></div><div class="storage-grid">${volumes.length ? volumes.map(volume => {
    if (volume.error) return `<article class="card storage-card"><div class="storage-name"><span class="storage-icon">${icon('disk')}</span><div><strong>${escapeHTML(volume.device)}</strong><span>${escapeHTML(volume.mountpoint)} · ${escapeHTML(volume.filesystem)}</span></div></div><div class="data-warning">${escapeHTML(volume.error)}</div></article>`;
    return `<article class="card storage-card"><div class="storage-head"><div class="storage-name"><span class="storage-icon">${icon('disk')}</span><div><strong>${escapeHTML(volume.device)}</strong><span>${escapeHTML(volume.mountpoint)} · ${escapeHTML(volume.filesystem)}</span></div></div><strong class="storage-percent">${Math.round(volume.percent)}%</strong></div><div class="progress"><i style="width:${Math.min(100, Math.max(0, volume.percent))}%"></i></div><div class="storage-stats"><div><span>Всего</span><strong>${fmtBytes(volume.total)}</strong></div><div><span>Занято</span><strong>${fmtBytes(volume.used)}</strong></div><div><span>Свободно</span><strong>${fmtBytes(volume.free)}</strong></div></div></article>`;
  }).join('') : '<div class="card empty-state"><div><strong>Разделы не найдены</strong></div></div>'}</div></section>`;
}

const appCatalog = [
  ['nginx','Nginx','Веб-сервер','server'],
  ['ssh','SSH','Удалённый доступ','terminal'],
  ['tailscale','Tailscale','Частная сеть','network'],
  ['docker','Docker','Контейнеры','box'],
  ['cockpit','Cockpit','Управление сервером','activity'],
  ['filebrowser','File Browser','Файловый интерфейс','folder'],
  ['uptime-kuma','Uptime Kuma','Мониторинг доступности','activity']
];

async function applications() {
  const { applications: detected } = await api('/api/apps');
  const byId = new Map(detected.map(app => [app.id, app]));
  return `<section><div class="page-heading"><div><h2>Приложения</h2><p>Наличие проверяется на сервере</p></div></div><div class="toolbar"><label class="search">${icon('search')}<input id="appSearch" type="search" placeholder="Найти приложение" aria-label="Поиск приложений"></label></div><div class="apps-grid" id="appsGrid">${appCatalog.map(([id,name,description,iconName])=>appCard(id,name,description,iconName,byId.get(id))).join('')}</div></section>`;
}

function appCard(id,name,description,iconName,detected) {
  const installed = Boolean(detected?.installed);
  const active = Boolean(detected?.active);
  return `<article class="card app-card" data-app="${escapeHTML(name.toLocaleLowerCase('ru'))}">
    <div class="app-head"><span class="app-logo">${icon(iconName)}</span><span class="app-state ${installed ? (active ? 'state-active' : 'state-installed') : ''}">${installed ? (active ? 'Работает' : 'Установлено') : 'Не обнаружено'}</span></div>
    <h3>${name}</h3><p>${description}</p>
    <button class="app-action" data-app-id="${id}" data-unit="${escapeHTML(detected?.unit || '')}" data-binary="${escapeHTML(detected?.binary || '')}">Подробности</button>
  </article>`;
}

const serviceNames = {
  nginx: 'Nginx',
  ssh: 'SSH',
  tailscale: 'Tailscale',
  docker: 'Docker',
  cockpit: 'Cockpit',
  filebrowser: 'File Browser',
  'uptime-kuma': 'Uptime Kuma'
};

async function servicePage() {
  const result = await api('/api/services');
  const rows = result.services.map(service => `<tr>
    <td><strong>${serviceNames[service.id] || escapeHTML(service.id)}</strong><div class="cell-sub">${escapeHTML(service.unit)}</div></td>
    <td><span class="service-state">${serviceState(service.state)}</span></td>
    <td>${service.uptime == null ? '—' : fmtUptime(service.uptime)}</td>
    <td><button class="table-action" data-service-id="${escapeHTML(service.id)}" aria-label="Подробнее: ${escapeHTML(service.unit)}">${icon('chevron')}</button></td>
  </tr>`).join('');
  return `<section><div class="page-heading"><div><h2>Службы</h2><p>Состояние systemd · только просмотр</p></div></div>
    ${result.available ? `<article class="card table-card"><table class="table"><thead><tr><th>Служба</th><th>Состояние</th><th>Активна</th><th></th></tr></thead><tbody>${rows}</tbody></table></article>` : `<div class="card empty-state"><div><strong>systemd недоступен</strong><span>${escapeHTML(result.error || '')}</span></div></div>`}
  </section>`;
}

function serviceState(state) {
  const labels = { active: 'Работает', inactive: 'Остановлена', failed: 'Ошибка', activating: 'Запускается', deactivating: 'Останавливается', 'not-found': 'Не установлена', unknown: 'Нет данных' };
  return labels[state] || escapeHTML(state || 'Нет данных');
}

async function deployPage() {
  const [templatesData, projectsData, networkData] = await Promise.all([
    api('/api/deploy/templates'),
    api('/api/deploy/projects'),
    api('/api/network')
  ]);
  const templates = templatesData.templates || [];
  const projects = projectsData.projects || [];
  const ts = networkData.tailscale || {};
  const tsIps = (ts.self && ts.self.ips) || [];
  const templateOptions = templates.map(item =>
    `<option value="${escapeHTML(item.id)}">${escapeHTML(item.label)}</option>`
  ).join('');
  const projectCards = projects.length ? projects.map(project => {
    const running = project.status === 'running';
    return `<article class="card app-card" data-project-id="${escapeHTML(project.id)}">
      <div class="app-head"><span class="app-logo">${icon('box')}</span><span class="app-state ${running ? 'state-active' : 'state-installed'}">${running ? 'Работает' : 'Остановлен'}</span></div>
      <h3>${escapeHTML(project.name)}</h3>
      <p>${escapeHTML(project.description || project.kind)} · ${escapeHTML(project.runtime)}${project.port ? ` · :${project.port}` : ''}</p>
      <div class="deploy-actions">
        ${currentRole === 'admin' ? `<button class="ghost-button" data-deploy-action="start" data-id="${escapeHTML(project.id)}">Старт</button>
        <button class="ghost-button" data-deploy-action="stop" data-id="${escapeHTML(project.id)}">Стоп</button>
        <button class="ghost-button" data-deploy-action="restart" data-id="${escapeHTML(project.id)}">Рестарт</button>` : ''}
        <button class="ghost-button" data-deploy-action="logs" data-id="${escapeHTML(project.id)}">Логи</button>
          ${currentRole === 'admin' ? `<button class="ghost-button" data-deploy-action="files" data-id="${escapeHTML(project.id)}">Файлы</button>
          ${project.kind === 'website' ? `<button class="ghost-button" data-deploy-action="tunnel" data-id="${escapeHTML(project.id)}">Публичная ссылка</button>` : ''}` : ''}
          ${currentRole === 'admin' ? `<button class="ghost-button" data-deploy-action="delete" data-id="${escapeHTML(project.id)}">Удалить</button>` : ''}
        </div>
      ${project.last_error ? `<div class="data-warning">${escapeHTML(project.last_error)}</div>` : ''}
    </article>`;
  }).join('') : `<div class="card empty-state"><div><strong>Проектов пока нет</strong><span>${currentRole === 'admin' ? 'Создайте бота или сайт через форму справа' : 'Проекты пока не созданы'}</span></div></div>`;

  return `<section>
    <div class="page-heading"><div><h2>Проекты</h2><p>Боты и сайты на сервере · панель остаётся в приватной сети</p></div></div>
    <div class="network-layout">
      <div>
        <div class="apps-grid" id="deployGrid">${projectCards}</div>
      </div>
      <div>
        <article class="card info-card mb">
          <h3>Новый проект</h3>
          ${currentRole === 'admin' ? `<form id="deployForm" class="deploy-form">
            <label>Имя<input name="name" required pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{0,47}" placeholder="my-bot"></label>
            <label>Шаблон<select name="template" id="deployTemplate" required>${templateOptions}</select></label>
            <label>Описание<input name="description" placeholder="Необязательно"></label>
            <label id="deployPortField" hidden>Порт<input name="port" type="number" min="1024" max="65535" placeholder="8088"></label>
            <label id="deployTokenField" hidden>BOT_TOKEN<input name="bot_token" type="password" autocomplete="off" placeholder="Токен бота"></label>
            <button class="primary-button" type="submit">Создать и подготовить</button>
          </form>
          <p class="muted-copy mt">Секреты не показываются после сохранения. Процессы слушают 127.0.0.1 — снаружи через Tailscale + Nginx.</p>`
          : '<p class="muted-copy">Создавать и запускать проекты может только администратор.</p>'}
        </article>
        <article class="card info-card">
          <h3>Удалённый доступ</h3>
          <div class="info-list">
            <div class="info-row"><span>Tailscale IP</span><strong>${tsIps.length ? tsIps.map(escapeHTML).join('<br>') : 'Нет данных'}</strong></div>
            <div class="info-row"><span>Панель</span><strong>через Nginx → 127.0.0.1:4173</strong></div>
            <div class="info-row"><span>SSH</span><strong>ssh user@${escapeHTML(tsIps[0] || '100.x.x.x')}</strong></div>
          </div>
        </article>
      </div>
    </div>
  </section>`;
}

function auditActionLabel(action) {
  const labels = {
    login: 'Вход',
    login_failed: 'Неудачный вход',
    logout: 'Выход',
    page_view: 'Открыт раздел',
    theme_changed: 'Изменена тема',
    account_created: 'Создан пользователь',
    account_role_changed: 'Изменены права',
    account_password_reset: 'Сброшен пароль',
    account_password_reset_failed: 'Не подтверждён пароль',
    account_deleted: 'Удалён пользователь',
    avatar_updated: 'Обновлена фотография',
    avatar_removed: 'Удалена фотография',
    deploy_created: 'Создан проект',
    deploy_started: 'Запущен проект',
    deploy_stopped: 'Остановлен проект',
    deploy_restarted: 'Перезапущен проект',
    deploy_deleted: 'Удалён проект',
    deploy_logs_viewed: 'Открыты логи проекта',
    deploy_files_viewed: 'Открыты файлы проекта',
    deploy_files_uploaded: 'Загружены файлы проекта',
    deploy_file_downloaded: 'Скачан файл проекта',
    deploy_tunnel_started: 'Открыта публичная ссылка сайта',
    deploy_tunnel_stopped: 'Закрыта публичная ссылка сайта',
    reaction_added: 'Добавлена реакция',
    reaction_removed: 'Убрана реакция',
    message_sent: 'Отправлено сообщение',
    announcement_sent: 'Разослано объявление',
    file_sent: 'Передан файл',
    file_downloaded: 'Скачан файл'
  };
  return labels[action] || action;
}

function auditCategory(action) {
  if (['login', 'login_failed', 'logout'].includes(action)) return 'access';
  if (action.startsWith('account_')) return 'accounts';
  if (action.startsWith('deploy_')) return 'projects';
  if (['message_sent', 'announcement_sent'].includes(action) || action.startsWith('file_') || action.startsWith('reaction_')) return 'exchange';
  return 'panel';
}

function auditCategoryLabel(category) {
  return ({
    access: 'Вход и доступ',
    accounts: 'Учётные записи',
    projects: 'Проекты',
    exchange: 'Обмен',
    panel: 'Панель'
  })[category] || 'Панель';
}

function auditRowsMarkup(events) {
  return events.map(event => `<tr data-audit-search="${escapeHTML([
    event.username,
    auditActionLabel(event.action),
    event.details,
    event.remote_address,
    event.user_agent
  ].join(' '))}" data-audit-user="${escapeHTML(event.username)}" data-audit-category="${auditCategory(event.action)}">
    <td><time class="audit-time" datetime="${escapeHTML(event.time)}"><span>${new Date(event.time).toLocaleDateString('ru-RU')}</span><span>${new Date(event.time).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</span></time></td>
    <td><strong>${escapeHTML(event.username)}</strong></td>
    <td><span class="audit-event">${escapeHTML(auditActionLabel(event.action))}</span><span class="audit-category">${escapeHTML(auditCategoryLabel(auditCategory(event.action)))}</span></td>
    <td>${escapeHTML(event.details || '—')}</td>
    <td><span class="audit-address">${escapeHTML(event.remote_address || '—')}</span>${event.user_agent ? `<span class="audit-agent" title="${escapeHTML(event.user_agent)}">${escapeHTML(event.user_agent)}</span>` : ''}</td>
  </tr>`).join('');
}

function filterAuditRows(query = '') {
  const search = query.trim().toLocaleLowerCase('ru-RU');
  const username = $('#auditUserFilter')?.value || '';
  const category = $('#auditCategoryFilter')?.value || '';
  let visible = 0;
  $$('[data-audit-search]').forEach(row => {
    const matches = row.dataset.auditSearch.toLocaleLowerCase('ru-RU').includes(search)
      && (!username || row.dataset.auditUser === username)
      && (!category || row.dataset.auditCategory === category);
    row.hidden = !matches;
    if (matches) visible += 1;
  });
  const count = $('#auditVisibleCount');
  if (count) count.textContent = `Показано ${visible} из ${state.auditEvents.length}`;
  const empty = $('#auditNoMatches');
  if (empty) empty.hidden = visible !== 0 || state.auditEvents.length === 0;
}

async function adminPage() {
  const [{ users }, { events }] = await Promise.all([
    api('/api/admin/users'),
    api('/api/admin/audit?limit=100')
  ]);
  state.auditEvents = events;
  const userRows = users.map(user => `<tr>
    <td><strong>${escapeHTML(user.username)}</strong>${user.username === currentUser ? '<div class="cell-sub">Вы</div>' : ''}</td>
    <td>${user.username === currentUser
      ? user.role === 'admin' ? 'Администратор' : 'Пользователь'
      : `<div class="admin-role-control"><select data-role-user="${escapeHTML(user.username)}" aria-label="Роль пользователя ${escapeHTML(user.username)}"><option value="user" ${user.role === 'user' ? 'selected' : ''}>Пользователь</option><option value="admin" ${user.role === 'admin' ? 'selected' : ''}>Администратор</option></select><button class="ghost-button" data-save-role="${escapeHTML(user.username)}">Сохранить</button></div>`}</td>
    <td>${user.username === currentUser
      ? '—'
      : `<div class="admin-account-actions"><button class="ghost-button" data-reset-password="${escapeHTML(user.username)}">Сбросить пароль</button>${user.role === 'admin' ? '' : `<button class="table-action" data-delete-user="${escapeHTML(user.username)}" aria-label="Удалить пользователя ${escapeHTML(user.username)}">${icon('trash')}</button>`}</div>`}</td>
  </tr>`).join('');
  const auditRows = auditRowsMarkup(events);
  const auditUsers = [...new Set(events.map(event => event.username))].sort((a, b) => a.localeCompare(b, 'ru'));
  return `<section>
    <div class="page-heading"><div><h2>Учётные записи и журнал</h2><p>Доступ только для администратора</p></div><button class="ghost-button" id="refreshAdmin">Обновить</button></div>
    <div class="admin-grid">
      <article class="card info-card">
        <h3>Новый пользователь</h3>
        <form id="createUserForm" class="admin-form">
          <label>Логин<input name="username" minlength="3" maxlength="32" pattern="[A-Za-z0-9._\\-]{3,32}" autocomplete="off" required></label>
          <label>Пароль<input name="password" type="password" minlength="12" maxlength="128" autocomplete="new-password" aria-describedby="passwordHelp" required><span id="passwordHelp">Не менее 12 символов</span></label>
          <button class="primary-button" type="submit">Создать учётную запись</button>
        </form>
        <p class="muted-copy mt">Пароль хранится на сервере только в виде хэша. Сессия пользователя действует до 30 дней.</p>
      </article>
      <article class="card table-card">
        <div class="table-heading"><h3>Пользователи</h3><span>${users.length}</span></div>
        <table class="table"><thead><tr><th>Логин</th><th>Роль</th><th></th></tr></thead><tbody>${userRows}</tbody></table>
      </article>
      <article class="card table-card admin-audit">
        <div class="table-heading"><h3>Журнал действий</h3><span id="auditVisibleCount">Показано ${events.length} из ${events.length}</span></div>
        <p class="muted-copy admin-audit-note">Входы, изменения учётных записей, проекты и обмен. Пароли и содержимое переписки не записываются.</p>
        ${events.length ? `<div class="audit-filters">
          <label class="sr-only" for="auditSearch">Поиск по журналу</label>
          <input id="auditSearch" class="audit-search" type="search" placeholder="Поиск: имя, действие, адрес">
          <label class="sr-only" for="auditUserFilter">Пользователь</label>
          <select id="auditUserFilter" class="audit-filter"><option value="">Все пользователи</option>${auditUsers.map(username => `<option value="${escapeHTML(username)}">${escapeHTML(username)}</option>`).join('')}</select>
          <label class="sr-only" for="auditCategoryFilter">Тип события</label>
          <select id="auditCategoryFilter" class="audit-filter"><option value="">Все события</option><option value="access">Вход и доступ</option><option value="accounts">Учётные записи</option><option value="projects">Проекты</option><option value="exchange">Обмен</option><option value="panel">Панель</option></select>
        </div>
        <div class="table-scroll"><table class="table"><thead><tr><th>Время</th><th>Пользователь</th><th>Событие</th><th>Подробности</th><th>Адрес и устройство</th></tr></thead><tbody id="auditRows">${auditRows}</tbody></table></div>
        <div id="auditNoMatches" class="audit-no-matches" role="status" hidden>По этим фильтрам записей нет.</div>
        <button class="ghost-button audit-more" id="loadOlderAudit" ${events.length < 100 ? 'hidden' : ''}>Загрузить более ранние</button>` : '<div class="empty-state"><div><strong>Записей пока нет</strong><span>Действия появятся после работы пользователей в панели.</span></div></div>'}
      </article>
    </div>
  </section>`;
}

function formatChatTime(timestamp) {
  return new Date(timestamp * 1000).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  });
}

function chatAvatarURL(username) {
  return `/api/chat/users/${encodeURIComponent(username)}/avatar`;
}

function chatMessageMarkup(message) {
  const own = message.sender === currentUser;
  const isFavoritesView = state.chatRecipient === '__favorites__';
  const reactions = new Map((message.reactions || []).map(item => [item.reaction, item]));
  const reactionMarkup = ['like', 'heart'].map(reaction => {
    const item = reactions.get(reaction);
    const count = item?.count || 0;
    const active = item?.reacted;
    const label = reaction === 'like' ? 'Нравится' : 'Сердце';
    return `<button class="chat-reaction ${active ? 'active' : ''}" data-chat-reaction="${reaction}" data-message-id="${message.id}" data-count="${count}" aria-label="${active ? 'Убрать реакцию' : 'Поставить реакцию'}: ${label}" title="${label}">${icon(reaction)}<span>${count || ''}</span></button>`;
  }).join('');
  const readStatus = own && !isFavoritesView
    ? `<span class="chat-read-status">${message.read_count ? `Прочитано · ${message.read_count}` : 'Отправлено'}</span>`
    : '';
  const content = message.kind === 'file'
    ? `<a class="chat-file-link" href="${escapeHTML(message.download_url)}" download="${escapeHTML(message.file_name)}">${icon('folder')}<span><strong>${escapeHTML(message.file_name)}</strong><small>${fmtBytes(message.file_size)} · хранится 7 дней</small></span>${icon('chevron')}</a>`
    : `<p>${escapeHTML(message.body)}</p>`;
  const favoriteAction = `<button class="chat-favorite ${message.is_favorite ? 'active' : ''}" data-chat-favorite="${message.id}" aria-label="${message.is_favorite ? 'Убрать из избранного' : 'В избранное'}" title="${message.is_favorite ? 'Убрать из избранного' : 'В избранное'}">${icon('star')}</button>`;
  return `<article class="chat-message ${own ? 'own' : ''} ${message.is_announcement ? 'announcement' : ''}" data-message-id="${message.id}">
    <div class="chat-message-meta"><div><img class="chat-user-avatar chat-message-avatar" src="${escapeHTML(own ? currentAvatar : chatAvatarURL(message.sender))}" alt="" loading="lazy" decoding="async"><strong>${own ? 'Вы' : escapeHTML(message.sender)}</strong>${message.is_announcement ? '<span class="chat-announcement-label">Объявление</span>' : ''}</div><time>${formatChatTime(message.created_at)}</time>${favoriteAction}</div>
    ${content}
    <div class="chat-message-footer"><div class="chat-reactions">${reactionMarkup}</div>${readStatus}</div>
  </article>`;
}

async function chatPage() {
  const [{ users, online_users: onlineUsers = [] }, storage] = await Promise.all([
    api('/api/chat/users'),
    api('/api/chat/storage')
  ]);
  if (!['__group__', '__favorites__'].includes(state.chatRecipient) && !users.includes(state.chatRecipient)) {
    state.chatRecipient = '__group__';
  }
  state.chatAfterId = 0;
  let conversationState = {};
  let messages;
  if (state.chatRecipient === '__favorites__') {
    messages = (await api('/api/chat/favorites')).messages;
  } else {
    const response = await api(`/api/chat/conversations/${encodeURIComponent(state.chatRecipient)}`);
    messages = response.messages;
    conversationState = response;
  }
  if (messages.length) state.chatAfterId = messages[messages.length - 1].id;
  const contacts = users.map(username =>
    `<button class="chat-contact" type="button" data-chat-recipient="${escapeHTML(username)}" aria-pressed="${username === state.chatRecipient}">
      <img class="chat-user-avatar" src="${escapeHTML(chatAvatarURL(username))}" alt="" loading="lazy" decoding="async">
      <span class="chat-contact-copy"><strong>${escapeHTML(username)}</strong><small>${onlineUsers.includes(username) ? 'В сети' : 'Не в сети'}</small></span>
    </button>`
  ).join('');
  const filesPercent = storage.quota_bytes
    ? Math.min(100, storage.used_bytes / storage.quota_bytes * 100)
    : 0;
  const favorites = state.chatRecipient === '__favorites__';
  const group = state.chatRecipient === '__group__';
  const heading = favorites ? 'Избранное' : group ? 'Общий чат' : state.chatRecipient;
  const description = favorites
    ? 'Сохранённые сообщения и файлы'
    : group ? 'Общая переписка всех пользователей панели' : 'Личный диалог';
  const onlineSet = new Set(conversationState.online_users || []);
  const presence = favorites
    ? ''
    : group
      ? `${onlineSet.size} в сети`
      : onlineSet.has(state.chatRecipient) ? 'В сети' : 'Не в сети';
  const typing = (conversationState.typing_users || []).length
    ? (group ? `Печатает: ${conversationState.typing_users.join(', ')}` : 'Печатает')
    : '';
  return `<section class="chat-page">
    <div class="page-heading"><div><h2>Чат</h2><p>Общий чат, личные сообщения и избранное</p></div>
      <div class="chat-storage"><div><strong>Файлы</strong><span>${fmtBytes(storage.used_bytes)} / ${fmtBytes(storage.quota_bytes)}</span></div><div class="chat-storage-track"><i style="width:${filesPercent}%"></i></div></div>
    </div>
    <div class="card chat-layout">
      <aside class="chat-contacts">
        <div class="chat-contact-groups">
          <section class="chat-contact-section" aria-label="Комнаты">
            <h3>Комнаты</h3>
            <div class="chat-contact-list">
              <button class="chat-contact" type="button" data-chat-recipient="__group__" aria-pressed="${group}">
                <span class="chat-contact-icon">${icon('globe')}</span>
                <span class="chat-contact-copy"><strong>Общий чат</strong><small>Общая переписка</small></span>
              </button>
              <button class="chat-contact" type="button" data-chat-recipient="__favorites__" aria-pressed="${favorites}">
                <span class="chat-contact-icon">${icon('star')}</span>
                <span class="chat-contact-copy"><strong>Избранное</strong><small>Сохранённые сообщения</small></span>
              </button>
            </div>
          </section>
          <section class="chat-contact-section" aria-label="Личные сообщения">
            <h3>Личные сообщения</h3>
            <div class="chat-contact-list">${contacts || '<p class="chat-contact-empty">Пользователей пока нет</p>'}</div>
          </section>
        </div>
        <p>Текст хранится 30 дней, файлы — 7 дней.</p>
        <p>Лимит файла ${fmtBytes(storage.max_file_bytes)} · свободно для обмена ${fmtBytes(storage.available_bytes)}</p>
      </aside>
      <div class="chat-conversation">
        <div class="chat-conversation-heading"><strong>${escapeHTML(heading)}</strong><span>${escapeHTML(description)}</span>
          ${favorites ? '' : `<div class="chat-presence-row"><span id="chatPresence">${escapeHTML(presence)}</span><span class="chat-typing" id="chatTypingStatus">${escapeHTML(typing)}</span></div>`}
        </div>
          <div class="chat-messages" id="chatMessages" role="log" aria-live="polite" aria-relevant="additions text">
            ${messages.length ? messages.map(chatMessageMarkup).join('') : `<div class="chat-empty">${favorites ? 'В избранном пока нет сообщений. Добавляйте их кнопкой со звездой.' : 'Сообщений пока нет'}</div>`}
          </div>
          ${favorites ? '' : `<form id="chatSendForm" class="chat-send-form">
            <label class="sr-only" for="chatMessageInput">Сообщение</label>
            <textarea id="chatMessageInput" name="body" maxlength="4000" rows="2" placeholder="Написать сообщение" required></textarea>
            <button class="primary-button" type="submit">Отправить</button>
          </form>
          <form id="chatFileForm" class="chat-file-form">
            <label class="ghost-button chat-file-pick">Выбрать файл<input id="chatFileInput" type="file"></label>
            <span id="chatFileName">Файлы доступны 7 дней</span>
            <button class="ghost-button" type="submit">Отправить файл</button>
          </form>`}
          ${group && currentRole === 'admin' ? `<form id="chatAnnouncementForm" class="chat-announcement-form">
            <label for="chatAnnouncementInput">Объявление всем</label>
            <textarea id="chatAnnouncementInput" name="body" maxlength="4000" rows="2" placeholder="Сообщение от администратора" required></textarea>
            <button class="ghost-button" type="submit">Разослать</button>
          </form>` : ''}
      </div>
    </div>
  </section>`;
}

const settings = () => {
  const theme = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
  return `<section><div class="page-heading"><div><h2>Настройки</h2><p>Параметры этой панели</p></div></div><div class="settings-grid">
    <article class="card setting-card"><h3>Оформление</h3><div class="setting-row"><div><strong>Тема</strong><span>Выберите оформление панели</span></div><div class="theme-choice"><button class="theme-option ${theme === 'dark' ? 'selected' : ''}" data-theme-choice="dark">Тёмная</button><button class="theme-option ${theme === 'light' ? 'selected' : ''}" data-theme-choice="light">Светлая</button></div></div>
    <div class="setting-row"><div><strong>Фон</strong><span>Однотонный. Изображение можно добавить позже</span></div><span class="setting-value">Без фото</span></div></article>
    <article class="card setting-card"><h3>Данные</h3><div class="setting-row"><div><strong>Обновление</strong><span>Данные в реальном времени</span></div><span class="setting-value" id="settingsDataState">${state.live && state.live.readyState === 1 ? 'Подключено' : 'Ожидание'}</span></div>
    <div class="setting-row"><div><strong>История</strong><span>SQLite · 5 мин / 1 ч / 24 ч</span></div><span class="setting-value">${state.historyRange === '5m' ? '5 мин' : state.historyRange === '1h' ? '1 ч' : '24 ч'}</span></div></article>
    <article class="card setting-card"><h3>Удалённый сервер</h3>
      <div class="setting-row"><div><strong>Tailscale</strong><span>Открывайте панель по MagicDNS/IP tailnet</span></div><span class="setting-value">Рекомендуется</span></div>
      <div class="setting-row"><div><strong>SSH</strong><span>Для файлов и отладки проектов в workspaces</span></div><span class="setting-value">Опционально</span></div>
    </article>
  </div></section>`;
};

function profileContent() {
  const role = currentRole === 'admin' ? 'Администратор' : 'Пользователь';
  return `<div class="profile-head"><img id="profilePreview" src="${escapeHTML(currentAvatar)}" alt="Фото профиля"><div><h2>${escapeHTML(currentUser || 'Пользователь')}</h2><p>${role} · вход сохранён на 30 дней</p></div></div>
    <div class="profile-avatar-actions">
      <input id="avatarInput" type="file" accept="image/jpeg,image/png,image/webp" hidden>
      <button class="ghost-button" id="chooseAvatar" type="button">Выбрать фото</button>
      <button class="ghost-button" id="removeAvatar" type="button">Убрать фото</button>
      <span>JPEG, PNG или WebP · до 10 МБ</span>
    </div>
    <button class="ghost-button" id="signOut">Выйти из панели</button>`;
}

function recordMetrics(metrics) {
  const last = state.metricHistory[state.metricHistory.length - 1];
  if (!last || Date.now() - last.time > 1000) {
    state.metricHistory.push({ time: Date.now(), cpu: Number(metrics.cpu_percent) || 0 });
    state.metricHistory = state.metricHistory.slice(-30);
    state.memoryHistory.push({ time: Date.now(), ram: Number(metrics.ram?.percent) || 0 });
    state.memoryHistory = state.memoryHistory.slice(-30);
  }
}

function recordNetworkHistory(data) {
  const primary = data.primary || {};
  let received = primary.receive_rate;
  let sent = primary.send_rate;
  if (received == null || sent == null) {
    const interfaces = data.interfaces || [];
    const measured = interfaces.filter(item =>
      item.is_up &&
      !item.virtual &&
      !/^(lo|docker|br-|veth|tailscale|tun|tap|virbr)/i.test(item.name) &&
      item.receive_rate != null &&
      item.send_rate != null
    );
    if (!measured.length) return;
    received = measured.reduce((total, item) => total + item.receive_rate, 0);
    sent = measured.reduce((total, item) => total + item.send_rate, 0);
  }
  const last = state.networkHistory[state.networkHistory.length - 1];
  if (last && Date.now() - last.time < 1000) return;
  state.networkHistory.push({
    time: Date.now(),
    received,
    sent,
    receivedPackets: primary.receive_packets_rate,
    sentPackets: primary.send_packets_rate
  });
  state.networkHistory = state.networkHistory.slice(-30);
}

async function renderPage(page, options = {}) {
  if (state.page === 'chat' && page !== 'chat' && state.chatTypingRecipient) {
    if (state.chatTypingTimer) clearTimeout(state.chatTypingTimer);
    state.chatTypingTimer = null;
    setChatTyping(state.chatTypingRecipient, false).catch(error => {
      if (error.message !== 'unauthorized') toast('Индикатор ввода', error.message);
    });
  }
  const requestId = ++state.renderId;
  state.page = page;
  const content = $('#pageContent');
  if (options.loading !== false) content.innerHTML = '<div class="loading-line" role="status">Загрузка данных сервера…</div>';
  $('#pageTitle').textContent = pageTitles[page][1];
  $('#pageEyebrow').textContent = pageTitles[page][0];
  $$('.nav-item').forEach(item => item.classList.toggle('active', item.dataset.page === page));
  history.replaceState(null, '', `#${page}`);
  const renderers = { overview, server, network, storage, deploy: deployPage, applications, services: servicePage, admin: adminPage, chat: chatPage, settings };
  try {
    const html = await renderers[page]();
    if (requestId !== state.renderId) return;
    content.innerHTML = html;
    bindPageEvents(page);
  } catch (error) {
    if (requestId !== state.renderId || error.message === 'unauthorized') return;
    content.innerHTML = `<div class="card empty-state"><div><strong>Не удалось получить данные</strong><span>${escapeHTML(error.message)}</span><button class="ghost-button" id="retryLoad">Повторить</button></div></div>`;
    $('#retryLoad').addEventListener('click', () => renderPage(page));
  }
}

function bindPageEvents(page) {
  $$('[data-history-range]').forEach(button => button.addEventListener('click', () => {
    state.historyRange = button.dataset.historyRange;
    localStorage.setItem('kyzko-history-range', state.historyRange);
    renderPage(state.page, { loading: false });
  }));

  if (page === 'network') {
    $('#connApply')?.addEventListener('click', () => {
      state.connFilters = {
        protocol: $('#connProtocol')?.value || '',
        state: $('#connState')?.value || '',
        process: ($('#connProcess')?.value || '').trim(),
        destination: ($('#connDestination')?.value || '').trim()
      };
      renderPage('network', { loading: false });
    });
  }

  if (page === 'server') {
    $('#refreshProcesses')?.addEventListener('click', async () => {
      try {
        await loadProcessSnapshot(true);
        renderPage('server', { loading: false });
      } catch (error) {
        toast('Процессы', error.message);
      }
    });
  }

  if (page === 'deploy') {
    const templateSelect = $('#deployTemplate');
    const syncTemplateFields = () => {
      const value = templateSelect?.value || '';
      const needsToken = value.startsWith('telegram-');
      const needsPort = value === 'static-site' || value === 'python-api';
      $('#deployTokenField').hidden = !needsToken;
      $('#deployPortField').hidden = !needsPort;
    };
    templateSelect?.addEventListener('change', syncTemplateFields);
    syncTemplateFields();
    $('#deployForm')?.addEventListener('submit', async event => {
      event.preventDefault();
      const form = event.target;
      const template = form.template.value;
      const payload = {
        name: form.name.value.trim(),
        template,
        description: form.description.value.trim(),
        env: {}
      };
      if (form.port.value) payload.port = Number(form.port.value);
      if (form.bot_token.value) payload.env.BOT_TOKEN = form.bot_token.value.trim();
      if (form.port.value && template === 'python-api') payload.env.PORT = String(form.port.value);
      try {
        await api('/api/deploy/projects', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        toast('Проекты', 'Проект создан');
        renderPage('deploy');
      } catch (error) {
        toast('Ошибка', error.message || 'Не удалось создать проект');
      }
    });
    $$('[data-deploy-action]').forEach(button => button.addEventListener('click', async () => {
      const id = button.dataset.id;
      const action = button.dataset.deployAction;
      try {
        if (action === 'delete') {
          if (!confirm('Удалить проект и его файлы?')) return;
          await api(`/api/deploy/projects/${id}`, { method: 'DELETE' });
          toast('Проекты', 'Проект удалён');
          renderPage('deploy');
          return;
        }
        if (action === 'logs') {
          await openDeployLogs(id);
          return;
        }
        if (action === 'files') {
          await openProjectFiles(id);
          return;
        }
        if (action === 'tunnel') {
          await openProjectTunnel(id);
          return;
        }
        await api(`/api/deploy/projects/${id}/${action}`, { method: 'POST' });
        toast('Проекты', action === 'start' ? 'Запущен' : action === 'stop' ? 'Остановлен' : 'Перезапущен');
        renderPage('deploy', { loading: false });
      } catch (error) {
        toast('Ошибка', error.message || 'Действие не выполнено');
      }
    }));
  }

  if (page === 'applications') {
    $('#appSearch').addEventListener('input', event => {
      const query = event.target.value.trim().toLocaleLowerCase('ru');
      $$('.app-card').forEach(card => card.hidden = !card.dataset.app.includes(query));
      if (!$$('.app-card').some(card => !card.hidden)) {
        $('#appsGrid').insertAdjacentHTML('beforeend','<div class="card empty-state" id="emptyApps"><div><strong>Ничего не найдено</strong></div></div>');
      } else $('#emptyApps')?.remove();
    });
    $$('.app-action').forEach(button => button.addEventListener('click', () => {
      const app = appCatalog.find(([id]) => id === button.dataset.appId);
      openModal(app?.[1] || 'Приложение', `<div class="info-list"><div class="info-row"><span>Пакет</span><strong>${escapeHTML(button.dataset.binary || 'не найден')}</strong></div><div class="info-row"><span>Служба</span><strong>${escapeHTML(button.dataset.unit || 'не обнаружена')}</strong></div></div>`);
    }));
  }
  if (page === 'services') {
    $$('.table-action').forEach(button => button.addEventListener('click', () => {
      const row = button.closest('tr');
      openModal(row.querySelector('strong').textContent, `<div class="info-list"><div class="info-row"><span>Состояние</span><strong>${escapeHTML(row.children[1].textContent)}</strong></div><div class="info-row"><span>Активна</span><strong>${escapeHTML(row.children[2].textContent)}</strong></div></div>`);
    }));
  }
  if (page === 'settings') {
    $$('.theme-option').forEach(button => button.addEventListener('click', () => {
      setTheme(button.dataset.themeChoice);
      recordPanelAction('theme_changed', button.dataset.themeChoice);
      renderPage('settings', { loading: false });
    }));
  }

  if (page === 'chat') {
    $$('[data-chat-recipient]').forEach(button => button.addEventListener('click', () => {
      const recipient = button.dataset.chatRecipient;
      if (recipient === state.chatRecipient) return;
      const previousRecipient = state.chatRecipient;
      if (state.chatTypingTimer) clearTimeout(state.chatTypingTimer);
      state.chatTypingTimer = null;
      setChatTyping(previousRecipient, false).catch(error => {
        if (error.message !== 'unauthorized') toast('Индикатор ввода', error.message);
      });
      state.chatRecipient = recipient;
      state.chatAfterId = 0;
      renderPage('chat', { loading: false });
    }));
    $('#chatMessageInput')?.addEventListener('input', event => {
      const recipient = state.chatRecipient;
      const input = event.currentTarget;
      if (state.chatTypingTimer) clearTimeout(state.chatTypingTimer);
      state.chatTypingTimer = setTimeout(() => {
        state.chatTypingTimer = null;
        const typing = Boolean(input.value.trim());
        setChatTyping(recipient, typing).catch(error => {
          if (error.message !== 'unauthorized' && !state.chatTypingErrorShown) {
            toast('Индикатор ввода', error.message);
            state.chatTypingErrorShown = true;
          }
        });
      }, 350);
    });
    $('#chatSendForm')?.addEventListener('submit', async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const input = form.elements.body;
      const button = form.querySelector('button[type="submit"]');
      const body = input.value.trim();
      if (!body || !state.chatRecipient) return;
      button.disabled = true;
      try {
        if (state.chatTypingTimer) clearTimeout(state.chatTypingTimer);
        state.chatTypingTimer = null;
        await setChatTyping(state.chatRecipient, false).catch(error => {
          if (error.message !== 'unauthorized') toast('Индикатор ввода', error.message);
        });
        await api(`/api/chat/conversations/${encodeURIComponent(state.chatRecipient)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ body })
        });
        input.value = '';
        await pollChatMessages();
      } catch (error) {
        toast('Не удалось отправить сообщение', error.message);
      } finally {
        button.disabled = false;
      }
    });
    $('#chatFileInput')?.addEventListener('change', event => {
      const file = event.target.files[0];
      $('#chatFileName').textContent = file
        ? `${file.name} · ${fmtBytes(file.size)}`
        : 'Файлы доступны 7 дней';
    });
    $('#chatFileForm')?.addEventListener('submit', async event => {
      event.preventDefault();
      const input = $('#chatFileInput');
      const file = input.files[0];
      if (!file || !state.chatRecipient) {
        toast('Обмен файлами', 'Сначала выберите файл');
        return;
      }
      if (file.size > 50 * 1024 * 1024) {
        toast('Обмен файлами', 'Размер файла не должен превышать 50 МБ');
        return;
      }
      const button = event.currentTarget.querySelector('button[type="submit"]');
      button.disabled = true;
      try {
        await api(`/api/chat/conversations/${encodeURIComponent(state.chatRecipient)}/files`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/octet-stream',
            'X-File-Name': encodeURIComponent(file.name)
          },
          body: file
        });
        input.value = '';
        $('#chatFileName').textContent = 'Файлы доступны 7 дней';
        await pollChatMessages();
        toast('Обмен файлами', 'Файл отправлен');
      } catch (error) {
        toast('Не удалось отправить файл', error.message);
      } finally {
        button.disabled = false;
      }
    });
    $('#chatAnnouncementForm')?.addEventListener('submit', async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const input = form.elements.body;
      const button = form.querySelector('button[type="submit"]');
      const body = input.value.trim();
      if (!body) return;
      button.disabled = true;
      try {
        await api('/api/chat/announcements', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ body })
        });
        input.value = '';
        await pollChatMessages();
        toast('Общий чат', 'Объявление опубликовано');
      } catch (error) {
        toast('Не удалось опубликовать объявление', error.message);
      } finally {
        button.disabled = false;
      }
    });
    $$('[data-chat-favorite]').forEach(button => button.addEventListener('click', async () => {
      const messageId = button.dataset.chatFavorite;
      const removing = button.classList.contains('active');
      button.disabled = true;
      try {
        await api(`/api/chat/favorites/${encodeURIComponent(messageId)}`, {
          method: removing ? 'DELETE' : 'PUT'
        });
        if (state.chatRecipient === '__favorites__') {
          state.chatAfterId = 0;
          renderPage('chat', { loading: false });
        } else {
          button.classList.toggle('active', !removing);
          const label = removing ? 'В избранное' : 'Убрать из избранного';
          button.setAttribute('aria-label', label);
          button.title = label;
        }
      } catch (error) {
        toast('Избранное', error.message);
        button.disabled = false;
      }
    }));
    $$('[data-chat-reaction]').forEach(button => button.addEventListener('click', async () => {
      const messageId = button.dataset.messageId;
      const reaction = button.dataset.chatReaction;
      const active = button.classList.contains('active');
      button.disabled = true;
      try {
        await api(`/api/chat/messages/${encodeURIComponent(messageId)}/reactions/${encodeURIComponent(reaction)}`, {
          method: active ? 'DELETE' : 'PUT'
        });
        const count = Math.max(0, Number(button.dataset.count || 0) + (active ? -1 : 1));
        button.dataset.count = String(count);
        button.classList.toggle('active', !active);
        button.querySelector('span').textContent = count ? String(count) : '';
        button.setAttribute('aria-label', `${active ? 'Поставить' : 'Убрать'} реакцию: ${reaction === 'like' ? 'Нравится' : 'Сердце'}`);
      } catch (error) {
        toast('Реакция', error.message);
      } finally {
        button.disabled = false;
      }
    }));
    const messages = $('#chatMessages');
    if (messages) messages.scrollTop = messages.scrollHeight;
  }

  if (page === 'admin') {
    $('#refreshAdmin')?.addEventListener('click', () => renderPage('admin', { loading: false }));
    $('#auditSearch')?.addEventListener('input', event => {
      filterAuditRows(event.target.value);
    });
    $('#auditUserFilter')?.addEventListener('change', () => filterAuditRows($('#auditSearch')?.value || ''));
    $('#auditCategoryFilter')?.addEventListener('change', () => filterAuditRows($('#auditSearch')?.value || ''));
    $('#loadOlderAudit')?.addEventListener('click', async event => {
      const button = event.currentTarget;
      const oldest = state.auditEvents[0]?.id;
      if (!oldest) return;
      button.disabled = true;
      try {
        const { events } = await api(`/api/admin/audit?limit=100&before_id=${oldest}`);
        if (!events.length) {
          button.hidden = true;
          return;
        }
        state.auditEvents = [...events, ...state.auditEvents];
        $('#auditRows')?.insertAdjacentHTML('afterbegin', auditRowsMarkup(events));
        filterAuditRows($('#auditSearch')?.value || '');
        button.hidden = events.length < 100;
      } catch (error) {
        toast('Журнал действий', error.message);
      } finally {
        button.disabled = false;
      }
    });
    $('#createUserForm')?.addEventListener('submit', async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const submit = form.querySelector('button[type="submit"]');
      submit.disabled = true;
      try {
        await api('/api/admin/users', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username: form.elements.username.value.trim(), password: form.elements.password.value })
        });
        toast('Учётная запись', 'Пользователь создан');
        renderPage('admin', { loading: false });
      } catch (error) {
        toast('Не удалось создать пользователя', error.message);
      } finally {
        submit.disabled = false;
      }
    });
    $$('[data-delete-user]').forEach(button => button.addEventListener('click', async () => {
      const username = button.dataset.deleteUser;
      if (!confirm(`Удалить пользователя ${username}?`)) return;
      try {
        await api(`/api/admin/users/${encodeURIComponent(username)}`, { method: 'DELETE' });
        toast('Учётная запись', 'Пользователь удалён');
        renderPage('admin', { loading: false });
      } catch (error) {
        toast('Не удалось удалить пользователя', error.message);
      }
    }));
    $$('[data-save-role]').forEach(button => button.addEventListener('click', async () => {
      const username = button.dataset.saveRole;
      const role = $(`[data-role-user="${CSS.escape(username)}"]`).value;
      button.disabled = true;
      try {
        await api(`/api/admin/users/${encodeURIComponent(username)}/role`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ role })
        });
        toast('Учётная запись', role === 'admin' ? 'Права администратора выданы' : 'Права пользователя обновлены');
        renderPage('admin', { loading: false });
      } catch (error) {
        toast('Не удалось изменить роль', error.message);
      } finally {
        button.disabled = false;
      }
    }));
    $$('[data-reset-password]').forEach(button => button.addEventListener('click', () => {
      const username = button.dataset.resetPassword;
      openModal('Сброс пароля', `<p class="modal-text">Старый пароль не показывается. Задайте новый; пользователь войдёт с ним, а его текущие сессии завершатся.</p>
        <form id="resetAccountPasswordForm" class="admin-form admin-password-reset">
          <label>Ваш пароль администратора<input name="admin_password" type="password" minlength="12" maxlength="128" autocomplete="current-password" required></label>
          <label>Новый пароль для ${escapeHTML(username)}<input name="new_password" type="password" minlength="12" maxlength="128" autocomplete="new-password" required><span>Не менее 12 символов</span></label>
          <button class="primary-button" type="submit">Подтвердить и сменить</button>
        </form>`);
      $('#resetAccountPasswordForm').addEventListener('submit', async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const submit = form.querySelector('button[type="submit"]');
        submit.disabled = true;
        try {
          await api(`/api/admin/users/${encodeURIComponent(username)}/password`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              admin_password: form.elements.admin_password.value,
              new_password: form.elements.new_password.value
            })
          });
          $('#modalBackdrop').hidden = true;
          toast('Учётная запись', 'Пароль сменён, старые сессии завершены');
          renderPage('admin', { loading: false });
        } catch (error) {
          toast('Не удалось сменить пароль', error.message);
        } finally {
          submit.disabled = false;
        }
      });
    }));
  }
}

async function setChatTyping(recipient, typing) {
  if (!recipient || recipient === '__favorites__') return;
  await api(`/api/chat/conversations/${encodeURIComponent(recipient)}/typing`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ typing })
  });
  state.chatTypingRecipient = typing ? recipient : null;
  state.chatTypingErrorShown = false;
}

function updateChatConversationState(payload, recipient) {
  const presence = $('#chatPresence');
  const typing = $('#chatTypingStatus');
  if (!presence || !typing) return;
  const onlineUsers = new Set(payload.online_users || []);
  presence.textContent = recipient === '__group__'
    ? `${onlineUsers.size} в сети`
    : onlineUsers.has(recipient) ? 'В сети' : 'Не в сети';
  const typingUsers = payload.typing_users || [];
  typing.textContent = typingUsers.length
    ? recipient === '__group__'
      ? `Печатает: ${typingUsers.join(', ')}`
      : 'Печатает'
    : '';
}

function updateChatReadReceipts(receipts = []) {
  receipts.forEach(receipt => {
    const message = $(`[data-message-id="${Number(receipt.message_id)}"]`);
    const status = message?.querySelector('.chat-read-status');
    if (status) {
      status.textContent = receipt.read_count ? `Прочитано · ${receipt.read_count}` : 'Отправлено';
    }
  });
}

function updateChatReactions(updates = []) {
  updates.forEach(update => {
    const message = $(`[data-message-id="${Number(update.message_id)}"]`);
    if (!message) return;
    const reactions = new Map((update.reactions || []).map(item => [item.reaction, item]));
    ['like', 'heart'].forEach(reaction => {
      const button = message.querySelector(`[data-chat-reaction="${reaction}"]`);
      if (!button) return;
      const item = reactions.get(reaction);
      const count = item?.count || 0;
      const active = Boolean(item?.reacted);
      button.dataset.count = String(count);
      button.classList.toggle('active', active);
      button.querySelector('span').textContent = count ? String(count) : '';
      button.setAttribute('aria-label', `${active ? 'Убрать' : 'Поставить'} реакцию: ${reaction === 'like' ? 'Нравится' : 'Сердце'}`);
    });
  });
}

async function pollChatMessages() {
  if (state.page !== 'chat' || !state.chatRecipient || state.chatRequestActive) return;
  state.chatRequestActive = true;
  const recipient = state.chatRecipient;
  try {
    const endpoint = recipient === '__favorites__'
      ? `/api/chat/favorites?after_id=${state.chatAfterId}`
      : `/api/chat/conversations/${encodeURIComponent(recipient)}?after_id=${state.chatAfterId}`;
    const response = await api(endpoint);
    const messages = response.messages || [];
    state.chatErrorShown = false;
    if (state.page !== 'chat' || state.chatRecipient !== recipient) return;
    if (recipient !== '__favorites__') {
      updateChatConversationState(response, recipient);
      updateChatReadReceipts(response.read_receipts);
      updateChatReactions(response.reaction_updates);
    }
    if (!messages.length) return;
    const container = $('#chatMessages');
    if (!container) return;
    container.querySelector('.chat-empty')?.remove();
    container.insertAdjacentHTML('beforeend', messages.map(chatMessageMarkup).join(''));
    state.chatAfterId = messages[messages.length - 1].id;
    container.scrollTop = container.scrollHeight;
  } catch (error) {
    if (error.message !== 'unauthorized' && !state.chatErrorShown) {
      toast('Сообщения', error.message);
      state.chatErrorShown = true;
    }
  } finally {
    state.chatRequestActive = false;
  }
}

function handleSocketChatEvent(payload) {
  if (!payload || payload.type !== 'chat_event') return;
  const { event, data } = payload;
  if (state.page !== 'chat') return;
  if (event === 'message_sent') {
    const recipient = data.recipient;
    if (recipient === state.chatRecipient || (recipient === '__group__' && state.chatRecipient === '__group__')) {
      pollChatMessages();
    }
  } else if (event === 'reaction_added' || event === 'reaction_removed') {
    const message = $(`[data-message-id="${data.message_id}"]`);
    if (message) {
      const button = message.querySelector(`[data-chat-reaction="${data.reaction}"]`);
      if (button) {
        const active = event === 'reaction_added';
        const count = Math.max(0, Number(button.dataset.count || 0) + (active ? 1 : -1));
        button.dataset.count = String(count);
        button.classList.toggle('active', active);
        button.querySelector('span').textContent = count ? String(count) : '';
        button.setAttribute('aria-label', `${active ? 'Убрать' : 'Поставить'} реакцию: ${data.reaction === 'like' ? 'Нравится' : 'Сердце'}`);
      }
    }
  } else if (event === 'favorite_added' || event === 'favorite_removed') {
    if (state.chatRecipient === '__favorites__') {
      state.chatAfterId = 0;
      renderPage('chat', { loading: false });
    } else {
      const button = $(`[data-chat-favorite="${data.message_id}"]`);
      if (button) {
        const active = event === 'favorite_added';
        button.classList.toggle('active', active);
        button.setAttribute('aria-label', active ? 'Убрать из избранного' : 'В избранное');
        button.title = active ? 'Убрать из избранного' : 'В избранное';
      }
    }
  } else if (event === 'typing' || event === 'presence') {
    if (state.chatRecipient && state.chatRecipient !== '__favorites__') {
      pollChatMessages();
    }
  }
}

function openModal(title, body) {
  $('#modalBackdrop .modal').classList.remove('wide');
  $('#modalContent').innerHTML = `<h2 id="modalTitle">${escapeHTML(title)}</h2><div class="modal-text">${body}</div>`;
  $('#modalBackdrop').hidden = false;
}

async function openDeployLogs(projectId, lineCount = 150) {
  const logs = await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/logs?lines=${lineCount}`);
  const lines = logs.lines || [];
  const content = lines.length
    ? lines.map(line => {
      const tone = /\b(error|critical|fatal|exception)\b/i.test(line)
        ? 'error'
        : /\b(warn|warning)\b/i.test(line) ? 'warning' : '';
      return `<span class="log-line ${tone}">${escapeHTML(line)}</span>`;
    }).join('\n')
    : 'В этом файле пока нет записей.';
  openModal(logs.name || 'Логи проекта', `<div class="deploy-log-toolbar">
    <span>${logs.available ? `${lines.length} строк` : 'Файл журнала ещё не создан'}</span>
    <label>Строк<select id="deployLogLines"><option value="50" ${lineCount === 50 ? 'selected' : ''}>50</option><option value="150" ${lineCount === 150 ? 'selected' : ''}>150</option><option value="300" ${lineCount === 300 ? 'selected' : ''}>300</option><option value="500" ${lineCount === 500 ? 'selected' : ''}>500</option></select></label>
    <button class="ghost-button" id="refreshDeployLogs" type="button">Обновить</button>
    <button class="ghost-button" id="copyDeployLogs" type="button" ${lines.length ? '' : 'disabled'}>Копировать</button>
  </div><pre class="log-view deploy-log" id="deployLogContent">${content}</pre>`);
  $('#modalBackdrop .modal').classList.add('wide');
  $('#deployLogLines').addEventListener('change', event => {
    openDeployLogs(projectId, Number(event.target.value)).catch(error => toast('Логи проекта', error.message));
  });
  $('#refreshDeployLogs').addEventListener('click', () => {
    openDeployLogs(projectId, lineCount).catch(error => toast('Логи проекта', error.message));
  });
  $('#copyDeployLogs').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(lines.join('\n'));
      toast('Логи проекта', 'Скопировано в буфер обмена');
    } catch (error) {
      toast('Не удалось скопировать', error.message || 'Разрешите доступ к буферу обмена');
    }
  });
}

async function openProjectFiles(projectId) {
  const { files } = await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/files`);
  const list = files.length
    ? `<div class="project-file-list">${files.map(file => `<div class="project-file-row">
        <span>${icon('file')}</span><strong>${escapeHTML(file.path)}</strong><small>${fmtBytes(file.size)}</small>
        <a class="ghost-button" href="/api/deploy/projects/${encodeURIComponent(projectId)}/files/download?path=${encodeURIComponent(file.path)}" download="${escapeHTML(file.path.split('/').pop())}">Скачать</a>
      </div>`).join('')}</div>`
    : '<div class="project-file-empty">Исходных файлов пока нет</div>';
  openModal('Файлы проекта', `<div class="project-files-body">
    <p>Показаны исходники. Журналы доступны отдельно; ссылки и системные файлы скрыты.</p>
    ${list}
    <form id="projectZipForm" class="project-zip-form">
      <label>ZIP-архив<input id="projectZipInput" type="file" accept=".zip,application/zip" required></label>
      <button class="primary-button" type="submit">Загрузить и распаковать</button>
      <small>До 25 МБ в архиве и 100 МБ после распаковки</small>
    </form>
  </div>`);
  $('#modalBackdrop .modal').classList.add('wide');
  $('#projectZipForm').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const file = $('#projectZipInput').files[0];
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.zip')) {
      toast('Файлы проекта', 'Выберите ZIP-архив');
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      toast('Файлы проекта', 'Размер архива не должен превышать 25 МБ');
      return;
    }
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const result = await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/files`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/zip' },
        body: file
      });
      toast('Файлы проекта', `Распаковано файлов: ${result.files_uploaded}`);
      await openProjectFiles(projectId);
    } catch (error) {
      toast('Не удалось загрузить архив', error.message);
      button.disabled = false;
    }
  });
}

async function openProjectTunnel(projectId) {
  const tunnel = await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/tunnel`);
  renderProjectTunnel(projectId, tunnel);
}

function renderProjectTunnel(projectId, tunnel) {
  const active = tunnel.status === 'active' && tunnel.url;
  const starting = tunnel.status === 'starting';
  const details = active
    ? `<p>Публикация активна. Доступ защищён логином и паролем, заданными при запуске.</p>
       <div class="tunnel-public-link"><span>Публичный адрес</span><a href="${escapeHTML(tunnel.url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(tunnel.url)}</a></div>
       <button class="ghost-button" id="stopProjectTunnel" type="button">Остановить публикацию</button>`
    : starting
      ? `<p>Создаётся защищённое соединение с ngrok. Панель не публикуется.</p><div class="loading-line" role="status">Ожидание адреса…</div>`
      : `<p>Опубликуется только этот сайт. Внешний доступ будет закрыт Basic Auth. Панель и API остаются приватными.</p>
         ${tunnel.error ? `<div class="data-warning">${escapeHTML(tunnel.error)}</div>` : ''}
         <form id="projectTunnelForm" class="deploy-form">
           <label>Логин<input name="username" value="${escapeHTML(currentUser)}" minlength="3" maxlength="32" pattern="[A-Za-z0-9._\\-]{3,32}" autocomplete="username" required></label>
           <label>Пароль<input name="password" type="password" minlength="12" maxlength="128" autocomplete="new-password" required></label>
           <label class="tunnel-confirm"><input name="confirm" type="checkbox" required>Подтверждаю, что сайт станет доступен из интернета</label>
           <button class="primary-button" type="submit">Создать защищённую ссылку</button>
         </form>
         <small>Нужны установленный ngrok agent и NGROK_AUTHTOKEN в окружении службы. Пароль не сохраняется в базе панели.</small>`;
  openModal('Публикация сайта', `<div class="tunnel-modal" data-project-tunnel="${escapeHTML(projectId)}">${details}</div>`);
  if (active) {
    $('#stopProjectTunnel').addEventListener('click', async event => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/tunnel`, { method: 'DELETE' });
        toast('Публикация сайта', 'Публичная ссылка закрыта');
        renderProjectTunnel(projectId, { status: 'stopped' });
      } catch (error) {
        button.disabled = false;
        toast('Не удалось закрыть ссылку', error.message);
      }
    });
  }
  if (starting) {
    setTimeout(async () => {
      if ($('#modalBackdrop').hidden || !$('#modalContent [data-project-tunnel]')) return;
      try {
        const status = await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/tunnel`);
        renderProjectTunnel(projectId, status);
      } catch (error) {
        toast('Публикация сайта', error.message);
      }
    }, 1200);
  }
  $('#projectTunnelForm')?.addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const result = await api(`/api/deploy/projects/${encodeURIComponent(projectId)}/tunnel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username: form.elements.username.value,
          password: form.elements.password.value
        })
      });
      form.elements.password.value = '';
      renderProjectTunnel(projectId, result);
    } catch (error) {
      button.disabled = false;
      toast('Не удалось опубликовать сайт', error.message);
    }
  });
}

function toast(title, message) {
  const toast = document.createElement('div');
  toast.className = 'toast';
  toast.innerHTML = `<div><strong>${escapeHTML(title)}</strong><span>${escapeHTML(message)}</span></div>`;
  $('#toastRegion').append(toast);
  setTimeout(() => toast.remove(), 3500);
}
function setTheme(theme) {
  if (!['light', 'dark'].includes(theme)) return;
  document.documentElement.dataset.theme = theme;
  localStorage.setItem('kyzko-theme', theme);
  document.querySelector('meta[name="theme-color"]').content = theme === 'light' ? '#f2f2f2' : '#242424';
}

async function recordPanelAction(action, details) {
  try {
    await api('/api/audit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, details })
    });
  } catch (error) {
    if (error.message !== 'unauthorized') toast('Журнал действий', error.message);
  }
}

function updateProfile(profile) {
  currentUser = profile.user;
  currentRole = profile.role === 'admin' ? 'admin' : 'user';
  currentAvatar = profile.avatar_url || '/kyzo.jpg';
  const avatar = $('#profileButton img');
  avatar.src = currentAvatar;
  avatar.alt = `Фото профиля ${currentUser}`;
  $('#profileButton').setAttribute('aria-label', `Профиль: ${currentUser}`);
  $('#adminNav').hidden = currentRole !== 'admin';
}

async function loadProfile() {
  updateProfile(await api('/api/profile'));
}

function bindProfileEvents() {
  $('#signOut').addEventListener('click', logout);
  $('#chooseAvatar').addEventListener('click', () => $('#avatarInput').click());
  $('#avatarInput').addEventListener('change', async event => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      toast('Фотография профиля', 'Поддерживаются JPEG, PNG и WebP');
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      toast('Фотография профиля', 'Размер изображения — не более 10 МБ');
      return;
    }
    try {
      const result = await api('/api/profile/avatar', {
        method: 'PUT',
        headers: { 'Content-Type': file.type },
        body: file
      });
      currentAvatar = result.avatar_url;
      $('#profileButton img').src = currentAvatar;
      $('#profilePreview').src = currentAvatar;
      toast('Фотография профиля', 'Изображение обновлено');
    } catch (error) {
      toast('Не удалось обновить фотографию', error.message);
    }
  });
  $('#removeAvatar').addEventListener('click', async () => {
    try {
      const result = await api('/api/profile/avatar', { method: 'DELETE' });
      currentAvatar = result.avatar_url;
      $('#profileButton img').src = currentAvatar;
      $('#profilePreview').src = currentAvatar;
      toast('Фотография профиля', 'Используется изображение KYZKO');
    } catch (error) {
      toast('Не удалось убрать фотографию', error.message);
    }
  });
}

const savedTheme = localStorage.getItem('kyzko-theme');
setTheme(savedTheme || 'dark');

$$('.nav-item').forEach(item => item.addEventListener('click', async () => {
  const page = item.dataset.page;
  await recordPanelAction('page_view', pageTitles[page][1]);
  renderPage(page);
  $('#sidebar').classList.remove('open');
  $('#sidebarOverlay').classList.remove('open');
}));
$('#sidebarToggle').addEventListener('click', () => {
  const shell = $('.app-shell');
  shell.classList.toggle('collapsed');
  localStorage.setItem('kyzko-sidebar-collapsed', shell.classList.contains('collapsed') ? 'true' : 'false');
});
if (localStorage.getItem('kyzko-sidebar-collapsed') === 'true') $('.app-shell').classList.add('collapsed');
$('#mobileMenu').addEventListener('click', () => { $('#sidebar').classList.add('open'); $('#sidebarOverlay').classList.add('open'); });
$('#sidebarOverlay').addEventListener('click', () => { $('#sidebar').classList.remove('open'); $('#sidebarOverlay').classList.remove('open'); });
$('#profileButton').addEventListener('click', () => {
  $('#modalContent').innerHTML = profileContent();
  $('#modalBackdrop').hidden = false;
  bindProfileEvents();
});
$('#modalClose').addEventListener('click', () => $('#modalBackdrop').hidden = true);
$('#modalBackdrop').addEventListener('click', event => { if (event.target === $('#modalBackdrop')) $('#modalBackdrop').hidden = true; });
document.addEventListener('keydown', event => { if (event.key === 'Escape') $('#modalBackdrop').hidden = true; });

async function checkSession() {
  try {
    const response = await fetch('/api/session', { credentials: 'same-origin' });
    if (response.status === 401) return false;
    if (!response.ok) throw new Error(`Ошибка сервера: ${response.status}`);
    const data = await response.json();
    await loadProfile();
    currentUser = data.user;
    return true;
  } catch {
    throw new Error('Не удалось загрузить данные сессии панели');
  }
}

function showLogin() {
  document.body.classList.add('locked');
  $('#authScreen').hidden = false;
  $('#authError').textContent = '';
  setTimeout(() => $('#authPass').focus(), 60);
}

function hideLogin() {
  document.body.classList.remove('locked');
  $('#authScreen').hidden = true;
}

function connectLive() {
  if (state.live && (state.live.readyState === 0 || state.live.readyState === 1)) return;
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${protocol}://${location.host}/ws/live`);
  state.live = socket;
  socket.addEventListener('message', event => {
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }
    if (payload.type === 'chat_event') {
      handleSocketChatEvent(payload);
      return;
    }
    if (payload.type !== 'snapshot') return;
    if (payload.metrics) {
      state.lastMetrics = payload.metrics;
      recordMetrics(payload.metrics);
    }
    if (payload.network) {
      state.lastNetwork = payload.network;
      recordNetworkHistory(payload.network);
    }
    if (document.hidden || !$('#authScreen').hidden) return;
    // Network explorer keeps filter inputs — refresh only overview/server live
    if (['overview', 'server'].includes(state.page)) {
      renderPage(state.page, { loading: false });
    }
  });
  socket.addEventListener('close', () => {
    setTimeout(() => {
      if (!$('#authScreen').hidden) return;
      connectLive();
    }, 3000);
  });
  socket.addEventListener('error', () => {
    try { socket.close(); } catch {}
  });
}

async function startApp() {
  hideLogin();
  let initial = pageTitles[location.hash.slice(1)] ? location.hash.slice(1) : 'overview';
  if (initial === 'admin' && currentRole !== 'admin') initial = 'overview';
  await recordPanelAction('page_view', pageTitles[initial][1]);
  renderPage(initial);
  connectLive();
  if (!state.polling) {
    state.polling = setInterval(() => {
      if (document.hidden || !$('#authScreen').hidden) return;
      if (state.page === 'chat') {
        pollChatMessages();
        return;
      }
      if (state.live && state.live.readyState === 1) return;
      if (['overview', 'server', 'network'].includes(state.page)) renderPage(state.page, { loading: false });
    }, 5000);
  }
}

async function logout() {
  try {
    await fetch('/api/logout', { method: 'POST', credentials: 'same-origin' });
  } catch {
    $('#authError').textContent = 'Не удалось завершить сеанс на сервере';
    return;
  }
  currentUser = null;
  currentRole = 'user';
  $('#adminNav').hidden = true;
  if (state.live) state.live.close();
  $('#modalBackdrop').hidden = true;
  showLogin();
}

$('#authForm').addEventListener('submit', async event => {
  event.preventDefault();
  $('#authError').textContent = '';
  try {
    const response = await fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ username: $('#authUser').value.trim(), password: $('#authPass').value })
    });
    if (!response.ok) {
      $('#authError').textContent = response.status === 401 ? 'Неверное имя или пароль' : `Ошибка сервера: ${response.status}`;
      return;
    }
    const data = await response.json();
    currentUser = data.user;
    currentRole = data.role === 'admin' ? 'admin' : 'user';
    await loadProfile();
    $('#authPass').value = '';
    await startApp();
  } catch (error) {
    $('#authError').textContent = error.message || 'Ошибка входа в панель';
  }
});

checkSession().then(ok => {
  if (ok) {
    return startApp();
  }
  showLogin();
}).catch(() => {
  showLogin();
  $('#authError').textContent = 'Не удалось подключиться к серверу панели';
});
