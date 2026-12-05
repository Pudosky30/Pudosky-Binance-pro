import { aggregate, classifySignals, FILTERS, indicators, MINUTE, PERIODS, STRATEGIES, validateSeries } from './analysis.mjs';
import { FEE_RATE, MAX_BARS, settlement, SLIPPAGE, STAKE, STOP_ATR, TARGET_ATR } from './execution.mjs';
import { DAY } from './feed.mjs';
import { candleDigest } from './history-audit.mjs';
import { advanceResearch, createLedger, openTrade, summarize } from './simulation.mjs';

const LAB = 'laboratorio-demospot-1';
const FRAMES = Object.freeze({ '1m': '5m', '5m': '15m', '15m': '1h' });
const RULES = Object.freeze({
  emaSpreadATR: 0.1, breakATR: 0.15, wickATR: 0.2, reclaimATR: 0.1,
  volumeBreak: 1.2, volumePullback: 1, volumeReversal: 1.15, volumeImpulse: 1.5,
  highVolatility1h: 0.005, minTradesPerHoldout: 20, blockDays: 3, minBlocksPerHoldout: 5, alpha: 0.05,
});
const NAMES = { trend: 'Tendencia', ...STRATEGIES, volume: 'Impulso con volumen' };

const variants = [
  ...Object.keys(FRAMES).flatMap(interval => Object.entries(NAMES).map(([strategy, name]) =>
    ({ id: interval + ':' + strategy, interval, strategy, name, original: false }))),
  ...Object.entries(STRATEGIES).map(([strategy, name]) =>
    ({ id: 'v931:' + strategy, interval: '1m', strategy, name: name + ' V9.3.1', original: true })),
];
const models = variants.flatMap(variant => [1, -1].map(side => ({
  ...variant, key: variant.id + ':' + side, side, mode: side === 1 ? 'spot' : 'venta-hipotética',
})));

function trend(frame) {
  return Math.abs(frame.fast - frame.slow) > 0 &&
    Math.abs(frame.fast - frame.slow) >= RULES.emaSpreadATR * frame.atr ? frame.trend : 0;
}

export function labSignals(frame, prior, context, side) {
  if (!frame || !prior || !context || !(frame.priorAtr > 0)) return [];
  const { last, priorFast, priorAtr: atr, support, resistance, relativeVolume } = frame;
  const body = (last.close - last.open) * side;
  const direction = trend(context);
  const level = side === 1 ? resistance : support;
  const inverse = side === 1 ? support : resistance;
  const extreme = side === 1 ? last.low : last.high;
  const impulse = frame.histogram * side > 0 && body > 0;
  const closeBeyond = (last.close - level) * side;
  const closeFromInverse = (last.close - inverse) * side;
  return Object.entries({
    trend: direction === side && trend(frame) === side && trend(prior) !== side && impulse,
    pullback: direction === side && trend(frame) === side && (frame.previous.close - priorFast) * side > 0 &&
      (extreme - priorFast) * side <= 0 && (extreme - inverse) * side > 0 &&
      (last.close - priorFast) * side >= RULES.reclaimATR * atr && body > 0 && relativeVolume >= RULES.volumePullback,
    breakout: direction === side && closeBeyond >= RULES.breakATR * atr && impulse && relativeVolume >= RULES.volumeBreak,
    reversal: direction !== -side && (inverse - extreme) * side >= RULES.wickATR * atr &&
      closeFromInverse >= RULES.reclaimATR * atr && closeBeyond < 0 && body > 0 && relativeVolume >= RULES.volumeReversal,
    volume: direction !== -side && relativeVolume >= RULES.volumeImpulse && impulse &&
      body >= 0.5 * atr && (last.close - frame.previous.close) * side > 0,
  }).filter(([, passes]) => passes).map(([name]) => name);
}

function regime(hour) {
  const direction = ['bajista', 'lateral', 'alcista'][trend(hour) + 1];
  return direction + ':' + (hour.atr / hour.last.close >= RULES.highVolatility1h ? 'volatilidad-alta' : 'volatilidad-baja');
}

function makeWindow(id, from, until) {
  return { id, from, until, evaluated: 0, hold: null, holdDays: [], states: Object.fromEntries(models.map(model =>
    [model.key, { ledger: createLedger(), opportunities: 0, occupied: 0, netClosed: 0, peak: STAKE,
      maxDrawdown: 0, maxDrawdownPct: 0, days: [] }])) };
}

export function labWindows(from, until, days) {
  if (days < 30) return [{ id: 'historial completo', from, until }];
  const cut = from + Math.floor(days / 2) * DAY;
  const final = from + Math.floor(days * 3 / 4) * DAY;
  return [{ id: 'historial completo', from, until }, { id: 'desarrollo', from, until: cut },
    { id: 'validación 1', from: cut, until: final }, { id: 'validación 2', from: final, until }];
}

function closedVectors(bars) {
  const series = Object.fromEntries(Object.keys(PERIODS).map(interval =>
    [interval, interval === '1m' ? bars : aggregate(bars, interval)]));
  const cursors = Object.fromEntries(Object.keys(PERIODS).map(interval => [interval, 0]));
  const current = {};
  const prior = {};
  return bar => {
    const changed = new Set();
    for (const [interval, history] of Object.entries(series)) {
      const before = cursors[interval];
      let count = before;
      while (count < history.length && history[count].closeTime <= bar.closeTime) count++;
      if (count === before) continue;
      cursors[interval] = count;
      prior[interval] = before + 1 === count ? current[interval] :
        indicators(history.slice(Math.max(0, count - 121), count - 1));
      current[interval] = indicators(history.slice(Math.max(0, count - 120), count));
      changed.add(interval);
    }
    return { current, prior, changed };
  };
}

function liquidation(position, price) {
  return settlement(position.entry, price * (1 - position.side * SLIPPAGE), position.side);
}

function trackDrawdown(state, equity) {
  state.peak = Math.max(state.peak, equity);
  const drawdown = state.peak - equity;
  state.maxDrawdown = Math.max(state.maxDrawdown, drawdown);
  state.maxDrawdownPct = Math.max(state.maxDrawdownPct, 100 * drawdown / state.peak);
}

function researchStep(window, symbol, bar, signals) {
  window.evaluated++;
  window.hold ??= { entry: bar.open * (1 + SLIPPAGE), side: 1, peak: STAKE, maxDrawdown: 0, maxDrawdownPct: 0 };
  const terminal = bar.closeTime === window.until - 1;
  const dayEnd = (bar.closeTime + 1 - window.from) % DAY === 0;
  const mark = liquidation(window.hold, bar.close);
  trackDrawdown(window.hold, STAKE + mark.net);
  if (dayEnd || terminal) window.holdDays.push(mark.net);
  if (terminal) window.hold.result = { ...mark, entry: window.hold.entry, exit: bar.close * (1 - SLIPPAGE) };

  for (const model of models) {
    const state = window.states[model.key];
    const { ledger } = state;
    const trade = advanceResearch(ledger, symbol, bar);
    if (trade) state.netClosed += trade.net;
    const open = ledger.open[symbol];
    const marked = open?.entry != null ? liquidation(open, bar.close) : null;

    if (terminal && marked) {
      ledger.trades.push({ ...open, ...marked, exit: bar.close * (1 - open.side * SLIPPAGE),
        exitReference: bar.close, reason: 'Liquidación al corte', closed: bar.closeTime });
      state.netClosed += marked.net;
      delete ledger.open[symbol];
    }
    const equity = STAKE + state.netClosed + (terminal ? 0 : marked?.net ?? 0);
    trackDrawdown(state, equity);
    if (dayEnd || terminal) state.days.push(equity - STAKE);

    const signal = signals.get(model.key);
    if (!signal || terminal) continue;
    state.opportunities++;
    if (open) state.occupied++;
    else openTrade(ledger, symbol, signal);
  }
}

function metrics(trades) {
  const summary = summarize(trades);
  let wins = 0, losses = 0, maxTradeLoss = 0;
  for (const trade of trades) {
    wins += Math.max(0, trade.net);
    losses -= Math.min(0, trade.net);
    maxTradeLoss = Math.max(maxTradeLoss, -trade.net);
  }
  return { ...summary, count: trades.length, returnPct: 100 * summary.net / STAKE,
    winRatePct: trades.length ? 100 * summary.wins / trades.length : null,
    winningNet: wins, losingNetAbsolute: losses, maxTradeLoss, profitFactor: losses ? wins / losses : null,
    profitFactorStatus: losses ? 'finite' : wins ? 'sin pérdidas' : 'indefinido' };
}

function results(window) {
  const { id, from, until, evaluated, hold, holdDays, states } = window;
  const runs = Object.fromEntries(models.map(model => {
    const state = states[model.key];
    const trades = state.ledger.trades;
    const byRegime = Object.groupBy(trades, trade => trade.regime);
    return [model.key, { ...metrics(trades), byRegime: Object.fromEntries(Object.entries(byRegime)
      .map(([name, group]) => [name, metrics(group)])),
    maxDrawdown: state.maxDrawdown, maxDrawdownPct: state.maxDrawdownPct, dailyNet: state.days,
    opportunities: state.opportunities, occupied: state.occupied, rejectedAtEntry: state.ledger.entryRejected,
    trades }];
  }));
  return { id, from, until, evaluated, benchmarks: {
    cash: { net: 0, fees: 0, returnPct: 0, maxDrawdown: 0, maxDrawdownPct: 0 },
    buyAndHold: { ...hold.result, fees: hold.result.fee, returnPct: 100 * hold.result.net / STAKE,
      maxDrawdown: hold.maxDrawdown, maxDrawdownPct: hold.maxDrawdownPct, dailyNet: holdDays },
  }, runs };
}

function blockChanges(daily) {
  const changes = [];
  for (let end = RULES.blockDays - 1; end < daily.length; end += RULES.blockDays) {
    changes.push(daily[end] - (daily[end - RULES.blockDays] ?? 0));
  }
  return changes;
}

export function signP(values) {
  const positive = values.filter(value => value > 1e-9).length;
  const n = values.filter(value => Math.abs(value) > 1e-9).length;
  let term = 2 ** -n;
  let p = 0;
  for (let k = 0; k <= n; k++) {
    if (k >= positive) p += term;
    term *= (n - k) / (k + 1);
  }
  return Math.min(1, p);
}

function decisions(windows) {
  const holdouts = windows.filter(window => window.id.startsWith('validación'));
  const reports = models.map(model => {
    const runs = holdouts.map(window => window.runs[model.key]);
    const enough = runs.length === 2 && runs.every(run => run.count >= RULES.minTradesPerHoldout &&
      blockChanges(run.dailyNet).length >= RULES.minBlocksPerHoldout);
    const reports = { key: model.key, retained: false, status: 'Descartada · evidencia insuficiente',
      tradesByHoldout: runs.map(run => run.count), netByHoldout: runs.map(run => run.net) };
    if (model.side === -1) return { ...reports, status: 'Hipotética · fuera de Spot' };
    if (!enough) return reports;
    const cash = runs.flatMap(run => blockChanges(run.dailyNet));
    const excess = runs.flatMap((run, i) => blockChanges(run.dailyNet.map((net, day) =>
      net - holdouts[i].benchmarks.buyAndHold.dailyNet[day])));
    const p = Math.max(signP(cash), signP(excess));
    const beatsReferences = runs.every((run, i) => run.net > Math.max(0, holdouts[i].benchmarks.buyAndHold.net));
    const status = runs.every(run => run.net < 0) ? 'Deficitaria en ambas validaciones' :
      !beatsReferences ? 'No supera ambas referencias en cada validación' : 'Descartada · evidencia insuficiente tras corrección';
    return { ...reports, p, status, beatsReferences };
  });
  // The whole frozen Spot family counts in the correction, including tests with too few trades.
  const family = reports.filter((_, index) => models[index].side === 1).sort((a, b) => (a.p ?? 1) - (b.p ?? 1));
  let previous = 0;
  family.forEach((record, index) => {
    if (record.p == null) return;
    previous = Math.max(previous, Math.min(1, (family.length - index) * record.p));
    record.adjustedP = previous;
    if (record.beatsReferences && record.adjustedP < RULES.alpha) {
      record.retained = true;
      record.status = 'Supera el cribado estadístico';
    }
  });
  return reports;
}

export async function runStrategyLab(symbol, { bars, evaluatedFrom, end }, days) {
  validateSeries(bars, '1m');
  if (end - evaluatedFrom !== days * DAY || bars[0]?.openTime !== evaluatedFrom - 5 * DAY ||
      bars.at(-1)?.closeTime !== end - 1) {
    throw new Error('Historial DEMO insuficiente para un laboratorio con cinco días previos de calentamiento');
  }
  const windows = labWindows(evaluatedFrom, end, days).map(window => makeWindow(window.id, window.from, window.until));
  const calculate = closedVectors(bars);
  for (const bar of bars) {
    if (bar.openTime < evaluatedFrom) continue;
    const { current, prior, changed } = calculate(bar);
    if (!Object.keys(PERIODS).every(interval => current[interval])) throw new Error('Calentamiento DEMO incompleto');
    const signals = new Map();
    const condition = regime(current['1h']);
    for (const [interval, higher] of Object.entries(FRAMES)) {
      if (!changed.has(interval)) continue;
      for (const side of [1, -1]) {
        for (const strategy of labSignals(current[interval], prior[interval], current[higher], side)) {
          signals.set(interval + ':' + strategy + ':' + side, { interval, side, strategy, time: bar.openTime,
            atr: current[interval].priorAtr, maxBars: MAX_BARS * PERIODS[interval] / MINUTE, regime: condition });
        }
      }
    }
    for (const signal of classifySignals(current).signals) {
      signals.set('v931:' + signal.strategy + ':' + signal.side, { ...signal, interval: '1m', regime: condition });
    }
    for (const window of windows) {
      if (bar.openTime >= window.from && bar.openTime < window.until) researchStep(window, symbol, bar, signals);
    }
  }
  const segments = windows.map(results);
  return { schema: 1, lab: LAB, source: 'https://demo-api.binance.com/api/v3/klines', symbol, days,
    start: evaluatedFrom, end, inputSha256: await candleDigest(bars), rules: RULES, originalFilters: FILTERS,
    model: { stake: STAKE, feeRate: FEE_RATE, slippage: SLIPPAGE, stopATR: STOP_ATR,
      targetATR: TARGET_ATR, maxSignalBars: MAX_BARS, researchLossPause: false, liveLossPause: 3 },
    models, segments, decisions: decisions(segments), tuned: false };
}
