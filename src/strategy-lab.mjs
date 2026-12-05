import { aggregate, classifySignals, FILTERS, indicators, MINUTE, PERIODS, STRATEGIES, validateSeries } from './analysis.mjs';
import { COST_STRESS, FEE_RATE, MAX_BARS, MIN_NET_REWARD_RISK, measureLongFill, settlement, SLIPPAGE, STAKE, STOP_ATR, TARGET_ATR } from './execution.mjs';
import { DAY } from './feed.mjs';
import { candleDigest } from './history-audit.mjs';
import { ARCHIVE_CUTOFF, unusedGaps } from './historical-windows.mjs';
import { advanceResearch, createLedger, exitForBar, openTrade, summarize } from './simulation.mjs';
import { STUDY_CAPITAL, STUDY_CONTEXT, STUDY_INTERVALS, STUDY_RULES, STUDY_WARMUP_DAYS, STRUCTURAL_MODELS,
  ARCHIVE_MODELS, ARCHIVE_RULES, structuralRegime, structuralSignals, structuralWindows } from './structure-study.mjs';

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

function makeWindow({ id, from, until }, models, research) {
  const capital = research ? STUDY_CAPITAL : STAKE;
  return { id, from, until, capital, research, evaluated: 0, hold: null, holdDays: [], regimeMinutes: {},
    states: Object.fromEntries(models.map(model => [model.key, {
      ledger: createLedger(), opportunities: 0, occupied: 0, netClosed: 0, peak: capital,
      maxDrawdown: 0, maxDrawdownPct: 0, days: [],
      ...(research ? { minCash: capital, maxCommitted: 0, rejected: [] } : {}),
    }])) };
}

export function labWindows(from, until, days) {
  if (days < 30) return [{ id: 'historial completo', from, until }];
  const cut = from + Math.floor(days / 2) * DAY;
  const final = from + Math.floor(days * 3 / 4) * DAY;
  return [{ id: 'historial completo', from, until }, { id: 'desarrollo', from, until: cut },
    { id: 'validación 1', from: cut, until: final }, { id: 'validación 2', from: final, until }];
}

function closedVectors(bars, research) {
  const series = Object.fromEntries(Object.keys(PERIODS).map(interval =>
    [interval, interval === '1m' ? bars : aggregate(bars, interval)]));
  if (research) series['4h'] = aggregate(bars, STUDY_CONTEXT);
  const cursors = Object.fromEntries(Object.keys(series).map(interval => [interval, 0]));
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

function researchStep(window, symbol, bar, signals, models, condition) {
  window.evaluated++;
  const { capital, research } = window;
  window.regimeMinutes[condition] = (window.regimeMinutes[condition] ?? 0) + 1;
  window.hold ??= { entry: bar.open * (1 + SLIPPAGE), entryReference: bar.open, side: 1, peak: capital,
    maxDrawdown: 0, maxDrawdownPct: 0 };
  const terminal = bar.closeTime === window.until - 1;
  const dayEnd = (bar.closeTime + 1 - window.from) % DAY === 0;
  const mark = liquidation(window.hold, bar.close);
  trackDrawdown(window.hold, capital + mark.net);
  if (dayEnd || terminal) window.holdDays.push(mark.net);
  if (terminal) {
    const exit = bar.close * (1 - SLIPPAGE);
    window.hold.result = { ...mark, entry: window.hold.entry, exit,
      ...(research ? measureLongFill(window.hold, bar.close, exit, true) : {}) };
  }

  for (const model of models) {
    const state = window.states[model.key];
    const { ledger } = state;
    const entriesBefore = research ? ledger.entries : 0;
    const trade = advanceResearch(ledger, symbol, bar, research ? capital + state.netClosed : Infinity);
    if (research && ledger.entries > entriesBefore) {
      const committed = STAKE * (1 + FEE_RATE);
      state.maxCommitted = Math.max(state.maxCommitted, committed);
      state.minCash = Math.min(state.minCash, capital + state.netClosed - committed);
    }
    if (research && ledger.lastRejected) {
      state.rejected.push(ledger.lastRejected);
      delete ledger.lastRejected;
    }
    if (trade) state.netClosed += trade.net;
    const open = ledger.open[symbol];
    const marked = open?.entry != null ? liquidation(open, bar.close) : null;

    if (terminal && marked) {
      const exit = bar.close * (1 - open.side * SLIPPAGE);
      ledger.trades.push({ ...open, ...marked, exit, exitReference: bar.close, reason: 'Liquidación al corte',
        closed: bar.closeTime, ...(research ? measureLongFill(open, bar.close, exit, true) : {}) });
      state.netClosed += marked.net;
      delete ledger.open[symbol];
    }
    const equity = capital + state.netClosed + (terminal ? 0 : marked?.net ?? 0);
    if (research && (trade || terminal)) state.minCash = Math.min(state.minCash, capital + state.netClosed);
    trackDrawdown(state, equity);
    if (dayEnd || terminal) state.days.push(equity - capital);

    const signal = signals.get(model.key);
    if (!signal || terminal) continue;
    state.opportunities++;
    if (open) state.occupied++;
    else openTrade(ledger, symbol, signal);
  }
}

function metrics(trades, capital) {
  const summary = summarize(trades);
  let wins = 0, losses = 0, maxTradeLoss = 0;
  for (const trade of trades) {
    wins += Math.max(0, trade.net);
    losses -= Math.min(0, trade.net);
    maxTradeLoss = Math.max(maxTradeLoss, -trade.net);
  }
  return { ...summary, count: trades.length, returnPct: 100 * summary.net / capital,
    winRatePct: trades.length ? 100 * summary.wins / trades.length : null,
    winningNet: wins, losingNetAbsolute: losses, maxTradeLoss, profitFactor: losses ? wins / losses : null,
    profitFactorStatus: losses ? 'finite' : wins ? 'sin pérdidas' : 'indefinido' };
}

function structuralQuality(trades) {
  let referenceGross = 0, slippageCost = 0, stressNet = 0, targetNet = 0, stressedTargetNet = 0;
  let excursionTrades = 0, mfe = 0, mae = 0, bpsGap = 0;
  const exits = {};
  for (const trade of trades) {
    referenceGross += trade.referenceGross;
    slippageCost += trade.slippageCost;
    stressNet += trade.stressNet;
    targetNet += trade.targetNet;
    stressedTargetNet += trade.stressedTargetNet;
    bpsGap += 10_000 * (trade.entryReference / trade.plan.signalClose - 1);
    if (trade.excursionBars) {
      excursionTrades++;
      mfe += trade.mfeNet;
      mae += trade.maeNet;
    }
    exits[trade.reason] = (exits[trade.reason] ?? 0) + 1;
  }
  return { referenceGross, slippageCost, stressNet, projectedTargetNetSum: targetNet,
    projectedStressedTargetNetSum: stressedTargetNet, meanEntryGapBps: trades.length ? bpsGap / trades.length : null,
    excursionTrades, meanMfeNet: excursionTrades ? mfe / excursionTrades : null,
    meanMaeNet: excursionTrades ? mae / excursionTrades : null, exits };
}

export function compareHorizons(trades, bars, until) {
  const start = bars[0].openTime;
  const paired = [];
  for (const trade of trades) {
    if (trade.openTime + 240 * MINUTE > until) continue;
    const first = (trade.openTime - start) / MINUTE;
    const compare = minutes => {
      for (let index = first; index < first + minutes; index++) {
        const bar = bars[index];
        const fill = exitForBar(trade, bar, minutes);
        if (fill) return { closed: bar.closeTime, ...fill,
          ...settlement(trade.entry, fill.exit, trade.side),
          ...measureLongFill(trade, fill.exitReference, fill.exit, !fill.limit) };
      }
    };
    paired.push({ entry: trade.openTime, entryPrice: trade.entry, stop: trade.stop, target: trade.target,
      '1h': compare(60), '4h': compare(240) });
  }
  const totals = key => ({
    net: paired.reduce((sum, pair) => sum + pair[key].net, 0),
    stressedNet: paired.reduce((sum, pair) => sum + pair[key].stressNet, 0),
  });
  return { count: paired.length, excludedAtCutoff: trades.length - paired.length,
    '1h': totals('1h'), '4h': totals('4h'), paired };
}

function results(window, models, bars) {
  const { id, from, until, capital, research, evaluated, hold, holdDays, states, regimeMinutes } = window;
  const describe = trades => ({ ...metrics(trades, capital), ...(research ? structuralQuality(trades) : {}) });
  const runs = Object.fromEntries(models.map(model => {
    const state = states[model.key];
    const trades = state.ledger.trades;
    const byRegime = Object.groupBy(trades, trade => trade.regime);
    return [model.key, { ...describe(trades), byRegime: Object.fromEntries(Object.entries(byRegime)
      .map(([name, group]) => [name, describe(group)])),
    maxDrawdown: state.maxDrawdown, maxDrawdownPct: state.maxDrawdownPct, dailyNet: state.days,
    opportunities: state.opportunities, occupied: state.occupied, rejectedAtEntry: state.ledger.entryRejected,
    ...(research ? { rejectedForCapital: state.ledger.capitalRejected ?? 0, minFreeCash: state.minCash,
      maxCommitted: state.maxCommitted, endingCash: capital + state.netClosed, rejected: state.rejected,
      horizons: compareHorizons(trades, bars, until) } : {}),
    trades }];
  }));
  return { id, from, until, evaluated, ...(research ? { regimeMinutes } : {}), benchmarks: {
    cash: { net: 0, fees: 0, returnPct: 0, maxDrawdown: 0, maxDrawdownPct: 0 },
    buyAndHold: { ...hold.result, fees: hold.result.fee, returnPct: 100 * hold.result.net / capital,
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

function decisions(windows, models, research) {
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
    const survivesCosts = !research || runs.every(run => run.stressNet > 0);
    const status = runs.every(run => run.net < 0) ? 'Deficitaria en ambas validaciones' :
      !beatsReferences ? 'No supera ambas referencias en cada validación' :
        !survivesCosts ? 'Descartada · sensible a los costes' : 'Descartada · evidencia insuficiente tras corrección';
    return { ...reports, p, status, beatsReferences, survivesCosts };
  });
  // The whole frozen Spot family counts in the correction, including tests with too few trades.
  const family = reports.filter((_, index) => models[index].side === 1).sort((a, b) => (a.p ?? 1) - (b.p ?? 1));
  let previous = 0;
  family.forEach((record, index) => {
    if (record.p == null) return;
    previous = Math.max(previous, Math.min(1, (family.length - index) * record.p));
    record.adjustedP = previous;
    if (record.beatsReferences && record.survivesCosts && record.adjustedP < RULES.alpha) {
      record.retained = true;
      record.status = 'Supera el cribado estadístico';
    }
  });
  return reports;
}

export async function runStrategyLab(symbol, { bars, evaluatedFrom, end }, days, { previousCutoff, archive } = {}) {
  const research = previousCutoff !== undefined || archive !== undefined;
  const selectedModels = archive ? ARCHIVE_MODELS : research ? STRUCTURAL_MODELS : models;
  const warmupDays = research ? STUDY_WARMUP_DAYS : 5;
  validateSeries(bars, '1m');
  if (end - evaluatedFrom !== days * DAY || bars[0]?.openTime !== evaluatedFrom - warmupDays * DAY ||
      bars.at(-1)?.closeTime !== end - 1) {
    throw new Error('Historial DEMO insuficiente para el periodo y el calentamiento requeridos');
  }
  if (archive && (archive.cutoff !== ARCHIVE_CUTOFF || archive.selected?.from !== evaluatedFrom ||
      archive.selected?.until !== end || archive.selected?.warmupFrom !== bars[0].openTime ||
      !archive.declaredRanges?.length || !unusedGaps(archive.declaredRanges, archive.firstOpen).some(gap =>
        gap.from <= bars[0].openTime && gap.until >= end))) {
    throw new Error('La evaluación de archivo no coincide con una ventana DEMO libre antes del corte');
  }
  const definitions = research ? structuralWindows(evaluatedFrom, end, days, archive ? evaluatedFrom : previousCutoff) :
    labWindows(evaluatedFrom, end, days);
  const windows = definitions.map(window => makeWindow(window, selectedModels, research));
  const calculate = closedVectors(bars, research);
  for (const bar of bars) {
    if (bar.openTime < evaluatedFrom) continue;
    const { current, prior, changed } = calculate(bar);
    if (!Object.keys(PERIODS).every(interval => current[interval])) throw new Error('Calentamiento DEMO incompleto');
    const signals = new Map();
    const context = research ? current['4h'] : current['1h'];
    if (!context) throw new Error('Calentamiento DEMO incompleto de 4h');
    const condition = research ? structuralRegime(context) : regime(context);
    if (research) {
      for (const interval of STUDY_INTERVALS) {
        if (!changed.has(interval)) continue;
        for (const signal of structuralSignals(current[interval], context, interval, condition, bar.openTime,
          archive ? prior[interval] : undefined)) {
          signals.set(interval + ':' + signal.strategy + ':1', signal);
        }
      }
    } else {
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
    }
    for (const window of windows) {
      if (bar.openTime >= window.from && bar.openTime < window.until) researchStep(window, symbol, bar, signals, selectedModels, condition);
    }
  }
  const segments = windows.map(window => results(window, selectedModels, bars));
  return { schema: 1, lab: archive ? 'archivo-demospot-1' : research ? 'estructura-demospot-1' : LAB,
    source: 'https://demo-api.binance.com/api/v3/klines', symbol, days,
    start: evaluatedFrom, end, inputSha256: await candleDigest(bars), rules: RULES, originalFilters: FILTERS,
    model: { stake: STAKE, feeRate: FEE_RATE, slippage: SLIPPAGE, stopATR: STOP_ATR,
      targetATR: TARGET_ATR, maxSignalBars: MAX_BARS, researchLossPause: false, liveLossPause: 3 },
    ...(research ? { previousCutoff, warmupDays, structuralRules: STUDY_RULES, stress: COST_STRESS,
      capital: STUDY_CAPITAL, minimumNetRewardRisk: MIN_NET_REWARD_RISK, stressUsesSameReferenceFills: true,
      horizonProtocol: 'Mismas entradas y costes, stops y objetivos fijos, 60 o 240 minutos; sin cartera contrafactual.',
      validationEvidence: archive ? 'Ventana excluida de los informes anteriores declarados' :
        'Inicio igual o posterior al corte anterior declarado por el usuario' } : {}),
    ...(archive ? { archive, archiveRules: ARCHIVE_RULES } : {}),
    models: selectedModels, segments, decisions: decisions(segments, selectedModels, research), tuned: false };
}
