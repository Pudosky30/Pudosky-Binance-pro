import { analyze, MINUTE, PERIODS, SYMBOLS, STRATEGIES } from './analysis.mjs';
import { DemoFeed } from './feed.mjs';
import { createLedger, EMERGENCY_KEY, STAKE, summarize } from './simulation.mjs';
import { drawChart } from './chart.mjs';
import { aligned, assessLive, livePlans } from './live-decisions.mjs';
import { ARCHIVE_MODELS } from './structure-study.mjs';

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
let historicalReport;
let labReport;
let historicalCandles;
const alerted = new Map();
const analysisCache = {};
const decisions = new Map();
const liveModels = Object.fromEntries(ARCHIVE_MODELS.map(model => [model.strategy, model.name]));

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
} });

function seriesFor(symbol) {
  const slots = feed.slots[symbol];
  return Object.fromEntries(Object.entries(slots).map(([interval, slot]) => [interval, slot.closed]));
}

function assessMarket(symbol, series) {
  const minute = series['1m'].at(-1);
  const key = minute?.closeTime;
  const sessions = decisions.get(symbol) ?? [];
  if (!decisions.has(symbol)) decisions.set(symbol, sessions);
  let record = sessions.at(-1);
  if (record?.key !== key || record?.session !== feed.session) {
    const assessment = livePlans(series);
    if (!assessment) return 'Esperando cierres sincronizados y contexto de 4h.';
    record = { key, session: feed.session, regime: assessment.regime,
      previousRegime: assessment.previousRegime, plans: assessment.plans,
      candles: Object.fromEntries(Object.entries(series).map(([interval, bars]) =>
        [interval, bars.map(bar => bar.original)])), reviews: [] };
    sessions.push(record);
    if (sessions.length > 5) sessions.shift();
  }
  const context = record.previousRegime && record.previousRegime !== record.regime ?
    '4h · cambio de ' + record.previousRegime + ' a ' + record.regime : 'Contexto ' + record.regime + ' de 4h';
  if (!record.plans.length) return context + ' · sin plan confirmado en este cierre.';
  const quote = feed.entryQuote(symbol);
  const risk = emergency || Boolean(ledger.halt) || !storageAvailable;
  const reviews = record.plans.map(plan => ({
    strategy: plan.strategy, interval: plan.interval, ...assessLive(plan, quote, risk),
  }));
  const last = record.reviews.at(-1);
  if (!last || last.quote?.eventTime !== quote?.eventTime || last.riskBlocked !== risk) {
    record.reviews.push({ quote, riskBlocked: risk, reviews });
    if (record.reviews.length > 40) record.reviews.shift();
  }
  return context + ' | ' + reviews.map(item => liveModels[item.strategy] + ' ' + item.interval + ' · ' +
    (item.allowed ? fmt(item.prices.netRewardRisk) + ':1 neto · stop ' + fmt(item.prices.stop) +
      ' · objetivo ' + fmt(item.prices.target) + ' · apto para estudio' : item.reason)).join(' | ');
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
    const indicatorWindows = Object.fromEntries(Object.entries(series).map(([interval, bars]) => [interval, bars.slice(-120)]));
    analysisCache[symbol] = { key, series: series['1m'], result: aligned(series) ? analyze(indicatorWindows) : null };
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
  setText('entry-decision', emergency ? 'Parada de emergencia activa.' :
    healthy ? assessMarket(symbol, seriesFor(symbol)) : 'Entrada bloqueada · datos sin verificar o atrasados.');
  get('export-live-candles').disabled = !decisions.get(symbol)?.length;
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
  get('lab-run').disabled = emergency || Boolean(worker);
  get('research-run').disabled = emergency || Boolean(worker);
  get('archive-run').disabled = emergency || Boolean(worker);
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
  const header = 'cierre_utc,mercado,estrategia,direccion,motivo,importe_usdt,bruto_usdt,comision_usdt,neto_usdt,' +
    'tramo,senal_cierre_utc,entrada_utc,entrada_referencia,entrada_ejecutada,salida_referencia,salida_ejecutada,' +
    'cantidad_btc_o_activo,comision_entrada,comision_salida,stop,objetivo,vela_ambigua';
  const values = trades.map(trade => [new Date(trade.closed).toISOString(), trade.symbol, trade.strategy,
    trade.side === 1 ? 'compra' : 'venta', trade.reason, STAKE, trade.gross, trade.fee, trade.net,
    trade.segment, new Date(trade.time + MINUTE - 1).toISOString(), new Date(trade.openTime).toISOString(),
    trade.entryReference, trade.entry, trade.exitReference, trade.exit, trade.quantity, trade.entryFee,
    trade.exitFee, trade.stop, trade.target, trade.ambiguous].join(','));
  downloadFile([header, ...values].join('\n'), 'text/csv;charset=utf-8', filename);
}

function downloadFile(content, type, filename) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const download = document.createElement('a');
  download.href = url;
  download.download = filename;
  download.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

get('export-live-candles').onclick = () => {
  const symbol = get('symbol').value;
  const records = (decisions.get(symbol) ?? []).map(({ session, ...record }) => record);
  downloadFile(JSON.stringify({ schema: 1, source: 'Binance Spot DEMO', symbol, automatic: EXECUTION_AUTHORIZED,
    statusAtExport: get('entry-decision').textContent, records }),
    'application/json', 'pudosky-decisiones-vivo-demo.json');
};

get('export-candles').onclick = () => {
  if (historicalCandles) downloadFile(JSON.stringify(historicalCandles), 'application/json', 'pudosky-velas-originales-demo.json');
};

get('export').onclick = () => exportTrades(ledger.trades, 'pudosky-v93-simulacion.csv');
get('export-history').onclick = () => exportTrades(historicalTrades, 'pudosky-v93-evaluacion.csv');
get('export-audit').onclick = () =>
  downloadFile(JSON.stringify(historicalReport, null, 2), 'application/json', 'pudosky-v93-auditoria.json');

function renderLab() {
  const segment = labReport.segments[Number(get('lab-segment').value)];
  const side = get('lab-side').value;
  const condition = get('lab-regime').value;
  const structural = Boolean(labReport.structuralRules);
  get('lab-slippage').hidden = !structural;
  get('lab-stress').hidden = !structural;
  setText('lab-method', labReport.archive ?
    'Estudio Spot previo al 5 de septiembre de 2026. Se excluyeron los periodos declarados y se verificó la continuidad.' : structural ?
    'Estudio Spot posterior al corte anterior. El escenario de costes elevados conserva las referencias de ejecución.' :
    'El cribado usa dos tramos de validación y las referencias de efectivo y comprar y mantener.');
  setText('lab-range', label(labReport.symbol) + ' · ' + segment.evaluated + ' velas evaluadas · ' +
    new Date(segment.from).toISOString().slice(0, 16) + ' a ' +
    new Date(segment.until).toISOString().slice(0, 16) + ' UTC (corte excluido)' +
    (structural && condition ? ' · ' + (segment.regimeMinutes[condition] ?? 0) + ' min en ' + condition : ''));
  const verdicts = Object.fromEntries(labReport.decisions.map(decision => [decision.key, decision.status]));
  const comparison = labReport.models.filter(model => model.mode === side).map(model => {
    const overall = segment.runs[model.key];
    const s = condition ? overall.byRegime[condition] : overall;
    return [model.name, model.interval, s?.count ?? 0, fmt(s?.net), s ? fmt(s.returnPct) + ' %' : '—', fmt(s?.fees),
      ...(structural ? [fmt(s?.slippageCost), fmt(s?.stressNet)] : []),
      fmt(s?.maxDrawdown), s?.profitFactorStatus === 'sin pérdidas' ? 'Sin pérdidas' : fmt(s?.profitFactor),
      s?.winRatePct == null ? '—' : fmt(s.winRatePct) + ' %', verdicts[model.key]];
  });
  if (!condition && side === 'spot') {
    for (const [title, s] of [['Referencia · Efectivo', segment.benchmarks.cash],
      ['Referencia · Comprar y mantener', segment.benchmarks.buyAndHold]]) {
      comparison.push([title, '—', '—', fmt(s.net), fmt(s.returnPct) + ' %', fmt(s.fees),
        ...(structural ? [fmt(s.slippageCost ?? 0), fmt(s.stressNet ?? 0)] : []),
        fmt(s.maxDrawdown), '—', '—', 'Referencia']);
    }
  }
  rows('lab-rows', comparison, structural ? 12 : 10, 'Sin resultados para esta selección.');
  get('horizon-panel').hidden = !structural;
  if (structural) rows('horizon-rows', labReport.models.map(model => {
    const pair = segment.runs[model.key].horizons;
    return [model.name, model.interval, pair.count, pair.excludedAtCutoff,
      pair.count ? fmt(pair['1h'].net) : '—', pair.count ? fmt(pair['4h'].net) : '—'];
  }), 6, 'Sin entradas comparables.');
}

for (const id of ['lab-segment', 'lab-side', 'lab-regime']) get(id).onchange = renderLab;
get('export-lab').onclick = () =>
  downloadFile(JSON.stringify(labReport, null, 2), 'application/json',
    labReport.archive ? 'pudosky-archivo-demo.json' : labReport.structuralRules ?
      'pudosky-estudio-15m-1h-demo.json' : 'pudosky-laboratorio-demo.json');

function finishHistory(message) {
  worker?.terminate();
  worker = null;
  get('backtest').disabled = emergency;
  get('lab-run').disabled = emergency;
  get('research-run').disabled = emergency;
  get('archive-run').disabled = emergency;
  setText('historical-status', message);
}

get('backtest').onclick = () => runHistory(false);
get('lab-run').onclick = () => runHistory(true);
get('research-run').onclick = () => runHistory(true, true);
get('archive-run').onclick = () => runHistory(true, true, {
  confirmed: get('archive-complete').checked,
  files: [...get('archive-files').files],
  manual: get('archive-manual').value,
});

function runHistory(laboratory, structural = false, archiveSearch) {
  if (emergency || worker) return;
  const symbol = get('symbol').value;
  get('backtest').disabled = true;
  get('lab-run').disabled = true;
  get('research-run').disabled = true;
  get('archive-run').disabled = true;
  get('export-candles').disabled = true;
  historicalCandles = null;
  if (laboratory) {
    get('lab-panel').hidden = true;
    labReport = null;
  } else {
    get('historical-details').hidden = true;
    historicalTrades = [];
    historicalReport = null;
    rows('historical', [], 8, 'Evaluación en curso.');
  }
  setText('historical-status', 'Descargando historial DEMO de ' + label(symbol) + '…');
  try {
    worker = new Worker(new URL('./history-worker.mjs', import.meta.url), { type: 'module' });
    worker.onmessage = ({ data }) => {
      if (data.progress?.candidate) {
        const { candidate, attempt } = data.progress;
        setText('historical-status', 'Verificando ventana DEMO ' + attempt + ' · ' +
          new Date(candidate.from).toISOString().slice(0, 10) + ' a ' +
          new Date(candidate.until).toISOString().slice(0, 10) + ' UTC');
        return;
      }
      if (data.progress) {
        const { downloaded, total } = data.progress;
        setText('historical-status', downloaded === total ? 'Evaluando tramos y verificando el historial…' :
          'Descargando historial DEMO de ' + label(symbol) + ' · ' + downloaded + ' / ' + total + ' velas');
        return;
      }
      if (data.error) {
        if (!laboratory) rows('historical', [], 8, 'Evaluación sin resultados.');
        finishHistory(data.error);
        return;
      }
      historicalCandles = data.candles;
      get('export-candles').disabled = !historicalCandles;
      if (data.labReport) {
        labReport = data.labReport;
        get('lab-segment').replaceChildren(...labReport.segments.map((part, index) => new Option(part.id, index)));
        get('lab-segment').selectedIndex = labReport.segments.length - 1;
        const regimes = structural ? new Set(['alcista', 'bajista', 'lateral']) : new Set(labReport.segments.flatMap(part =>
          Object.values(part.runs).flatMap(run => Object.keys(run.byRegime))));
        get('lab-regime').replaceChildren(new Option('Todas', ''), ...[...regimes].sort().map(regime =>
          new Option(regime.replace(':', ' · ').replace('-', ' '), regime)));
        get('lab-side').value = 'spot';
        get('lab-side').disabled = structural;
        get('lab-panel').hidden = false;
        renderLab();
        finishHistory(label(symbol) + (archiveSearch ? ' · Archivo DEMO · ' :
          structural ? ' · Investigación 15m y 1h · ' : ' · Laboratorio DEMO · ') +
          labReport.segments[0].evaluated + ' velas evaluadas');
        return;
      }
      historicalReport = data.report;
      const { segments, bars, start, end } = historicalReport;
      rows('historical', segments.flatMap(segment => Object.entries(segment.stats).map(([name, s]) => [
        segment.id, STRATEGIES[name], s.wins, s.losses, s.even, fmt(s.fees), fmt(s.net),
        [s.halt, s.unsettled ? 'Posición sin cierre' : '', s.confirmed === 0 ? 'Sin señales confirmadas' : '']
          .filter(Boolean).join(' · ') || 'Completada',
      ])), 8, '');
      historicalTrades = segments.flatMap(segment => segment.trades.map(trade => ({ ...trade, segment: segment.id })));
      rows('historical-trades', tradeRows(historicalTrades), 8, 'No hubo operaciones cerradas en el periodo.');
      get('historical-details').hidden = false;
      const evaluated = segments.reduce((sum, segment) => sum + segment.evaluated, 0);
      finishHistory(label(symbol) + ' · ' + bars + ' velas · ' + evaluated +
        ' evaluadas · ' + date.format(start) + ' a ' + date.format(end - 1) + ' COL');
    };
    worker.onerror = () => {
      if (!laboratory) rows('historical', [], 8, 'Evaluación sin resultados.');
      finishHistory('No se pudo iniciar la evaluación.');
    };
    worker.postMessage({ symbol, days: Number(get('days').value), endDate: get('history-end').value, laboratory, structural, priorCutoffDate: get('research-prior').value, archiveSearch });
  } catch {
    if (!laboratory) rows('historical', [], 8, 'Evaluación sin resultados.');
    finishHistory('No se pudo iniciar la evaluación.');
  }
}

setInterval(schedule, 1000);
renderLedger();
render();
