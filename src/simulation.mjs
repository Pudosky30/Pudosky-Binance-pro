import { aggregate, classifySignals, indicators, validateSeries, MINUTE, PERIODS, STRATEGIES } from './analysis.mjs';
import { coversCosts, FEE_RATE, levels, measureLongFill, reviewEntry, settlement, SLIPPAGE, STAKE, MAX_BARS } from './execution.mjs';

export { STAKE } from './execution.mjs';

export const EMERGENCY_KEY = 'pudosky-v93-emergency';

export function createLedger() {
  return { open: {}, lastSignal: {}, trades: [], losses: 0, halt: null, entries: 0, entryRejected: 0 };
}

export function openTrade(ledger, symbol, signal) {
  if (ledger.halt || ledger.open[symbol] || (ledger.lastSignal[symbol] ?? -1) >= signal.time) return false;
  ledger.lastSignal[symbol] = signal.time;
  ledger.open[symbol] = { ...signal, symbol, last: signal.time, entry: null };
  return true;
}

export function advance(ledger, symbol, bar) {
  const trade = advanceResearch(ledger, symbol, bar);
  if (!trade) return;
  ledger.losses = trade.net < 0 ? ledger.losses + 1 : 0;
  if (ledger.losses >= 3) ledger.halt ??= 'Tres pérdidas consecutivas';
}

export function advanceResearch(ledger, symbol, bar, freeCash = Infinity) {
  const position = ledger.open[symbol];
  if (!position || bar.openTime <= position.last) return;
  if (bar.openTime !== position.last + MINUTE) {
    ledger.halt = 'Discontinuidad en una operación virtual';
    return;
  }
  const { side, atr } = position;
  if (position.entry === null) {
    const review = position.plan ? reviewEntry(bar.open, position.plan) : null;
    const prices = review ? review.prices : levels(bar.open, side, atr);
    if (position.plan && freeCash + 1e-9 < STAKE * (1 + FEE_RATE)) {
      ledger.capitalRejected = (ledger.capitalRejected ?? 0) + 1;
      delete ledger.open[symbol];
      return;
    }
    if (review ? !review.allowed : !coversCosts(prices, side)) {
      ledger.entryRejected = (ledger.entryRejected ?? 0) + 1;
      if (position.plan) {
        ledger.lastRejected = { openTime: bar.openTime, open: bar.open, signalTime: position.time,
          regime: position.regime, plan: position.plan, prices, reason: review.reason };
      }
      delete ledger.open[symbol];
      return;
    }
    Object.assign(position, prices, { entryReference: bar.open, openTime: bar.openTime });
    ledger.entries = (ledger.entries ?? 0) + 1;
  }
  position.last = bar.openTime;
  const { entry } = position;
  const fill = exitForBar(position, bar);
  if (!fill) {
    if (position.plan) {
      const favorableNet = settlement(entry, bar.high * (1 - SLIPPAGE), 1).net;
      const adverseNet = settlement(entry, bar.low * (1 - SLIPPAGE), 1).net;
      position.mfeNet = Math.max(position.mfeNet ?? -Infinity, favorableNet);
      position.maeNet = Math.min(position.maeNet ?? Infinity, adverseNet);
      position.excursionBars = (position.excursionBars ?? 0) + 1;
    }
    return;
  }
  const { exit, exitReference, reason, ambiguous, limit } = fill;
  const trade = { ...position, exit, exitReference, ...settlement(entry, exit, side), reason, ambiguous, closed: bar.closeTime };
  if (position.plan) Object.assign(trade, measureLongFill(position, exitReference, exit, !limit));
  ledger.trades.push(trade);
  delete ledger.open[symbol];
  return trade;
}

export function exitForBar(position, bar, maxBars = position.maxBars ?? MAX_BARS) {
  const { side, stop, target } = position;
  const adverse = side === 1 ? bar.low : bar.high;
  const favorable = side === 1 ? bar.high : bar.low;
  const hitStop = (adverse - stop) * side <= 0;
  const hitTarget = (favorable - target) * side >= 0;
  let price = null;
  let reason = 'Tiempo máximo';
  let limit = false;
  let ambiguous = false;
  if ((bar.open - stop) * side <= 0) {
    price = bar.open;
    reason = 'Stop con salto de precio';
  } else if ((bar.open - target) * side >= 0) {
    price = target;
    reason = 'Objetivo con salto de precio';
    limit = true;
  } else if (hitStop) {
    price = stop;
    reason = 'Stop';
    ambiguous = hitTarget;
  } else if (hitTarget) {
    price = target;
    reason = 'Objetivo';
    limit = true;
  } else if (bar.openTime - position.openTime >= (maxBars - 1) * MINUTE) {
    price = bar.close;
  }
  if (price === null) return null;
  const exit = limit ? price : price * (1 - side * SLIPPAGE);
  return { exit, exitReference: price, reason, ambiguous, limit };
}

export function backtest(symbol, bars, { from = 0, until = Infinity } = {}) {
  validateSeries(bars, '1m');
  const frames = Object.fromEntries(Object.keys(PERIODS).map(interval => [
    interval, interval === '1m' ? bars : aggregate(bars, interval),
  ]));
  const cursors = Object.fromEntries(Object.keys(PERIODS).map(interval => [interval, 0]));
  const cached = {};
  const ledgers = Object.fromEntries(Object.keys(STRATEGIES).map(strategy => [strategy, createLedger()]));
  const audit = Object.fromEntries(Object.keys(STRATEGIES).map(strategy => [
    strategy, { confirmed: 0, halted: 0, occupied: 0, rejected: 0, filters: {} },
  ]));
  let evaluated = 0;
  for (const bar of bars) {
    if (bar.openTime < from) continue;
    if (bar.openTime >= until) break;
    const confirmedFrames = {};
    for (const [interval, history] of Object.entries(frames)) {
      const start = cursors[interval];
      let end = start;
      while (end < history.length && history[end].closeTime <= bar.closeTime) end++;
      cursors[interval] = end;
      if (end !== start || !(interval in cached)) {
        cached[interval] = indicators(history.slice(Math.max(0, end - 120), end));
      }
      confirmedFrames[interval] = cached[interval];
    }
    if (Object.values(confirmedFrames).some(frame => !frame)) continue;
    const { signals, rejected } = classifySignals(confirmedFrames);
    evaluated++;

    for (const [strategy, ledger] of Object.entries(ledgers)) {
      advance(ledger, symbol, bar);
      const signal = signals.find(candidate => candidate.strategy === strategy);
      if (!signal) continue;
      const count = audit[strategy];
      count.confirmed++;
      if (ledger.halt) count.halted++;
      else if (ledger.open[symbol]) count.occupied++;
      else openTrade(ledger, symbol, signal);
    }
    for (const { strategy, reasons } of rejected) {
      const count = audit[strategy];
      count.rejected++;
      for (const reason of reasons) count.filters[reason] = (count.filters[reason] ?? 0) + 1;
    }
  }
  if (!evaluated) throw new Error('Historial insuficiente. Se requieren al menos 40 velas completas de una hora.');
  return { evaluated, ledgers, audit };
}

export function summarize(trades) {
  return trades.reduce((summary, trade) => {
    summary.net += trade.net;
    summary.fees += trade.fee;
    summary.gross += trade.gross;
    if (trade.ambiguous) summary.ambiguous++;
    if (trade.net > 0) summary.wins++;
    else if (trade.net < 0) summary.losses++;
    else summary.even++;
    return summary;
  }, { net: 0, gross: 0, fees: 0, wins: 0, losses: 0, even: 0, ambiguous: 0 });
}
