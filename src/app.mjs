import { analyze, MINUTE, PERIODS, SYMBOLS, STRATEGIES } from './analysis.mjs';
import { DemoFeed } from './feed.mjs';
import { advance, createLedger, EMERGENCY_KEY, openTrade, STAKE, summarize } from './simulation.mjs';
import { drawChart } from './chart.mjs';

const get = id => document.getElementById(id);
const label = symbol => symbol.replace('USDT', '/USDT');
const number = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 6 });
const date = new Intl.DateTimeFormat('es-CO', { timeZone: 'America/Bogota', dateStyle: 'short', timeStyle: 'short' });
const fmt = value => Number.isFinite(value) ? number.format(value) : '—';
// Market-data connection and historical evaluation never authorize execution.
const EXECUTION_AUTHORIZED = false;
const LEDGER_KEY = 'pudosky-v93-demo-ledger';
let emergency = false;
let storageAvailable = true;
let ledger = createLedger();
let audio, worker, frameRequest;
let historicalTrades = [];
const alerted = new Map();
const analysisCache = {};
const processed = {};

try {
  emergency = localStorage.getItem(EMERGENCY_KEY) === '1';
  const saved = localStorage.getItem(LEDGER_KEY);
  if (saved) ledger = JSON.parse(saved);
  if (!ledger?.open || !ledger.lastSignal || !Array.isArray(ledger.trades) || !Number.isInteger(ledger.losses)) {
    throw new Error('Registro inválido');
  }
} catch {
  storageAvailable = false;
  ledger = createLedger();
}

for (const symbol of SYMBOLS) get('symbol').add(new Option(label(symbol), symbol));
for (const interval of Object.keys(PERIODS)) get('interval').add(new Option(interval, interval));
const feed = new DemoFeed({ onChange: schedule, onClose: update => {
  delete analysisCache[update.symbol];
  if (!EXECUTION_AUTHORIZED || emergency || !storageAvailable || !navigator.locks) return;
  void simulate(update.symbol);
} });

function seriesFor(symbol) {
  const slots = feed.slots[symbol];
  return Object.fromEntries(Object.entries(slots).map(([interval, slot]) => [interval, slot.closed]));
}

function aligned(series) {
  const close = series['1m'].at(-1)?.closeTime + 1;
  return Object.entries(series).every(([interval, bars]) =>
    bars.at(-1)?.closeTime + 1 === Math.floor(close / PERIODS[interval]) * PERIODS[interval]);
}

async function simulate(symbol) {
  try {
    await navigator.locks.request(LEDGER_KEY, () => {
      if (emergency || localStorage.getItem(EMERGENCY_KEY) === '1' || !feed.healthy(symbol)) return;
      const series = seriesFor(symbol);
      if (!aligned(series)) return;
      const bar = series['1m'].at(-1);
      if ((processed[symbol] ?? -1) >= bar.openTime) return;
      const saved = localStorage.getItem(LEDGER_KEY);
      const next = saved ? JSON.parse(saved) : createLedger();
      advance(next, symbol, bar);
      const result = analyze(series);
      const signal = result?.signals.find(candidate => candidate.large) ?? result?.signals[0];
      if (signal) openTrade(next, symbol, signal);
      localStorage.setItem(LEDGER_KEY, JSON.stringify(next));
      processed[symbol] = bar.openTime;
      ledger = next;
      renderLedger();
    });
  } catch {
    storageAvailable = false;
    schedule();
  }
}

function schedule() {
  if (frameRequest) return;
  frameRequest = requestAnimationFrame(() => {
    frameRequest = null;
    render();
  });
}

function setText(id, content) {
  const node = get(id);
  if (node.textContent !== content) node.textContent = content;
}

function resultFor(symbol) {
  const series = seriesFor(symbol);
  const key = Object.values(series).map(bars => bars.at(-1)?.openTime).join('/');
  if (analysisCache[symbol]?.key !== key || analysisCache[symbol]?.series !== series['1m']) {
    analysisCache[symbol] = { key, series: series['1m'], result: aligned(series) ? analyze(series) : null };
  }
  return analysisCache[symbol].result;
}

function rows(id, values, columns, empty) {
  const body = get(id);
  const fragments = document.createDocumentFragment();
  for (const valuesForRow of values.length ? values : [[empty]]) {
    const row = fragments.appendChild(document.createElement('tr'));
    for (const value of valuesForRow) {
      const cell = row.appendChild(document.createElement('td'));
      cell.textContent = value;
      if (!values.length) cell.colSpan = columns;
    }
  }
  body.replaceChildren(fragments);
}

async function beep() {
  try {
    audio ??= new AudioContext();
    await audio.resume();
    const tone = audio.createOscillator();
    const gain = audio.createGain();
    tone.frequency.value = 740;
    gain.gain.setValueAtTime(.09, audio.currentTime);
    gain.gain.exponentialRampToValueAtTime(.001, audio.currentTime + .24);
    tone.connect(gain);
    gain.connect(audio.destination);
    tone.start();
    tone.stop(audio.currentTime + .25);
  } catch {
    get('sound').checked = false;
  }
}

let renderedSymbol, renderedResult, renderedHealthy;
function render() {
  const symbol = get('symbol').value;
  const interval = get('interval').value;
  const slot = feed.slots[symbol][interval];
  const minuteSlot = feed.slots[symbol]['1m'];
  const healthy = feed.healthy(symbol);
  const result = healthy ? resultFor(symbol) : null;
  const current = minuteSlot.live ?? minuteSlot.closed.at(-1);
  const latency = feed.latency(symbol);

  setText('status', feed.state);
  setText('pair', label(symbol));
  setText('price', healthy && current ? fmt(current.close) + ' USDT' : '—');
  setText('quality', healthy ? '4 intervalos verificados' : 'Sin verificar');
  setText('delay', latency ? latency.delay + ' ms' : '—');
  setText('rtt', latency ? latency.rtt + ' ms' : '—');
  const now = feed.session?.clock?.now();
  const seconds = now && Math.ceil((Math.floor(now / MINUTE) * MINUTE + MINUTE - now) / 1000);
  setText('countdown', healthy && seconds ?
    String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0') : '—');
  setText('execution', emergency ? 'Parada de emergencia activa' :
    ledger.halt ? 'Simulación pausada · ' + ledger.halt :
    EXECUTION_AUTHORIZED && storageAvailable && navigator.locks ? 'Simulación autorizada' : 'Ejecución automática desactivada');
  get('connect').disabled = feed.started || emergency;
  get('disconnect').disabled = !feed.started;
  get('backtest').disabled = emergency || Boolean(worker);
  get('emergency').textContent = emergency ? 'Restablecer monitor DEMO' : 'Parada de emergencia';

  drawChart(get('chart'), slot, healthy);
  get('chart').setAttribute('aria-label', 'Velas de ' + label(symbol) + ' · ' + interval +
    (healthy ? ' · datos verificados' : ' · datos sin verificar'));
  if (renderedSymbol !== symbol || renderedResult !== result || renderedHealthy !== healthy) {
    renderedSymbol = symbol;
    renderedResult = result;
    renderedHealthy = healthy;
    const signals = get('signals');
    signals.textContent = result?.signals.length ? '' : result ? 'Sin señal en la última vela cerrada.' : 'Sin señales verificadas.';
    for (const signal of result?.signals ?? []) {
      const line = document.createElement('span');
      line.className = signal.side === 1 ? 'up' : 'down';
      line.textContent = (signal.side === 1 ? 'COMPRA ' : 'VENTA ') + (signal.large ? 'GRANDE' : 'PEQUEÑA') +
        ' · ' + STRATEGIES[signal.strategy];
      signals.append(line);
    }
    const indicators = Object.entries(result?.frames ?? {}).map(([period, info]) => [
      period, ['Bajista', 'Lateral', 'Alcista'][info.trend + 1], fmt(info.support), fmt(info.resistance),
      fmt(info.rsi), fmt(info.fast) + ' / ' + fmt(info.slow), fmt(info.macd), fmt(info.atr), fmt(info.relativeVolume) + '×',
    ]);
    rows('indicators', indicators, 9, 'Esperando velas cerradas verificadas.');
  }

  const bounds = result?.frames['1m'];
  let alert = '';
  if (bounds && minuteSlot.live && bounds.atr > 0) {
    const price = minuteSlot.live.close;
    if (Math.abs(price - bounds.resistance) <= .3 * bounds.atr) alert = 'Resistencia';
    else if (Math.abs(price - bounds.support) <= .3 * bounds.atr) alert = 'Soporte';
  }
  setText('early', alert ? alert + ' cerca del precio · esperar cierre.' :
    bounds ? 'Sin prealerta.' : 'Esperando datos verificados.');
  if (alert && get('sound').checked) {
    const time = minuteSlot.live.openTime;
    if (alerted.get(symbol) !== time) {
      alerted.set(symbol, time);
      void beep();
    }
  }
}

function tradeRows(trades) {
  return trades.slice(-100).reverse().map(trade => [
    date.format(trade.closed), label(trade.symbol), STRATEGIES[trade.strategy], trade.side === 1 ? 'Compra' : 'Venta',
    trade.reason, fmt(trade.gross), fmt(trade.fee), fmt(trade.net),
  ]);
}

function renderLedger() {
  const s = summarize(ledger.trades);
  setText('totals', 'Ganadas ' + s.wins + ' · Perdidas ' + s.losses + ' · Comisiones ' + fmt(s.fees) +
    ' USDT · Neto ' + fmt(s.net) + ' USDT · Abiertas o pendientes ' + Object.keys(ledger.open).length);
  rows('ledger', tradeRows(ledger.trades), 8, 'Sin operaciones virtuales registradas.');
}

get('connect').onclick = () => { if (!emergency) feed.start(); };
get('disconnect').onclick = () => feed.stop();
get('symbol').onchange = schedule;
get('interval').onchange = schedule;
get('test-sound').onclick = () => void beep();
get('sound').onchange = () => { if (get('sound').checked) void beep(); };
get('emergency').onclick = () => {
  emergency = !emergency;
  if (emergency) {
    feed.stop();
    if (worker) finishHistory('Evaluación detenida.');
  }
  try {
    localStorage.setItem(EMERGENCY_KEY, emergency ? '1' : '0');
  } catch {
    storageAvailable = false;
  }
  schedule();
};
window.addEventListener('storage', event => {
  if (event.key === EMERGENCY_KEY && event.newValue === '1') {
    emergency = true;
    feed.stop();
    if (worker) finishHistory('Evaluación detenida.');
  }
});
window.addEventListener('resize', schedule);
window.addEventListener('pagehide', () => {
  if (worker) finishHistory('Evaluación detenida.');
  feed.stop();
});
function exportTrades(trades, filename) {
  const header = 'cierre_utc,mercado,estrategia,direccion,motivo,importe_usdt,bruto_usdt,comision_usdt,neto_usdt';
  const values = trades.map(trade => [new Date(trade.closed).toISOString(), trade.symbol, trade.strategy,
    trade.side === 1 ? 'compra' : 'venta', trade.reason, STAKE, trade.gross, trade.fee, trade.net].join(','));
  const url = URL.createObjectURL(new Blob([[header, ...values].join('\n')], { type: 'text/csv;charset=utf-8' }));
  const download = document.createElement('a');
  download.href = url;
  download.download = filename;
  download.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

get('export').onclick = () => exportTrades(ledger.trades, 'pudosky-v93-simulacion.csv');
get('export-history').onclick = () => exportTrades(historicalTrades, 'pudosky-v93-evaluacion.csv');

function finishHistory(message) {
  worker?.terminate();
  worker = null;
  get('backtest').disabled = emergency;
  setText('historical-status', message);
}

get('backtest').onclick = () => {
  if (emergency || worker) return;
  const symbol = get('symbol').value;
  get('backtest').disabled = true;
  get('historical-details').hidden = true;
  historicalTrades = [];
  setText('historical-status', 'Descargando historial DEMO de ' + label(symbol) + '…');
  rows('historical', [], 7, 'Evaluación en curso.');
  try {
    worker = new Worker(new URL('./history-worker.mjs', import.meta.url), { type: 'module' });
    worker.onmessage = ({ data }) => {
      if (data.error) {
        rows('historical', [], 7, 'Evaluación sin resultados.');
        finishHistory(data.error);
        return;
      }
      rows('historical', Object.entries(data.stats).map(([name, s]) => [STRATEGIES[name], s.wins, s.losses, s.even,
        fmt(s.fees), fmt(s.net), [s.halt, s.open ? 'Posición sin cierre' : ''].filter(Boolean).join(' · ') || 'Completada',
      ]), 7, '');
      historicalTrades = data.trades;
      rows('historical-trades', tradeRows(historicalTrades), 8, 'No hubo operaciones cerradas en el periodo.');
      get('historical-details').hidden = false;
      finishHistory(label(symbol) + ' · ' + data.bars + ' velas · ' + data.evaluated +
        ' evaluadas · ' + date.format(data.start) + ' a ' + date.format(data.end) + ' COL');
    };
    worker.onerror = () => {
      rows('historical', [], 7, 'Evaluación sin resultados.');
      finishHistory('No se pudo iniciar la evaluación.');
    };
    worker.postMessage({ symbol, days: Number(get('days').value) });
  } catch {
    rows('historical', [], 7, 'Evaluación sin resultados.');
    finishHistory('No se pudo iniciar la evaluación.');
  }
};

setInterval(schedule, 1000);
renderLedger();
render();
