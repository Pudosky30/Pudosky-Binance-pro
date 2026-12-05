import { analyze, aggregate, validateSeries, MINUTE, PERIODS, STRATEGIES } from './analysis.mjs';

export const STAKE = 10;
export const EMERGENCY_KEY = 'pudosky-v93-emergency';
const FEE = 0.001;
const SLIPPAGE = 0.0002;
const MAX_BARS = 20;

export function createLedger() {
  return { open: {}, lastSignal: {}, trades: [], losses: 0, halt: null };
}

export function openTrade(ledger, symbol, signal) {
  if (ledger.halt || ledger.open[symbol] || (ledger.lastSignal[symbol] ?? -1) >= signal.time) return false;
  ledger.lastSignal[symbol] = signal.time;
  ledger.open[symbol] = { ...signal, symbol, last: signal.time, entry: null };
  return true;
}

export function advance(ledger, symbol, bar) {
  const position = ledger.open[symbol];
  if (!position || bar.openTime <= position.last) return;
  if (bar.openTime !== position.last + MINUTE) {
    ledger.halt = 'Discontinuidad en una operación virtual';
    return;
  }
  const { side, atr } = position;
  if (position.entry === null) {
    position.entry = bar.open * (1 + side * SLIPPAGE);
    position.stop = position.entry - side * 1.5 * atr;
    position.target = position.entry + side * 3 * atr;
    position.openTime = bar.openTime;
  }
  position.last = bar.openTime;
  const { entry, stop, target } = position;
  const adverse = side === 1 ? bar.low : bar.high;
  const favorable = side === 1 ? bar.high : bar.low;
  let price = null;
  let reason = 'Tiempo máximo';
  if ((bar.open - stop) * side <= 0) {
    price = bar.open;
    reason = 'Stop con salto de precio';
  } else if ((adverse - stop) * side <= 0) {
    price = stop;
    reason = 'Stop';
  } else if ((favorable - target) * side >= 0) {
    price = target;
    reason = 'Objetivo';
  } else if (bar.openTime - position.openTime >= (MAX_BARS - 1) * MINUTE) {
    price = bar.close;
  }
  if (price === null) return;
  const exit = price * (1 - side * SLIPPAGE);
  const gross = STAKE * side * (exit / entry - 1);
  const fee = STAKE * FEE * (1 + exit / entry);
  const net = gross - fee;
  ledger.trades.push({ ...position, exit, gross, fee, net, reason, closed: bar.closeTime });
  delete ledger.open[symbol];
  ledger.losses = net < 0 ? ledger.losses + 1 : 0;
  if (ledger.losses >= 3) ledger.halt ??= 'Tres pérdidas consecutivas';
}

export function backtest(symbol, bars) {
  validateSeries(bars, '1m');
  const frames = Object.fromEntries(Object.keys(PERIODS).map(interval => [interval, aggregate(bars, interval)]));
  const cursors = Object.fromEntries(Object.keys(PERIODS).map(interval => [interval, 0]));
  const ledgers = Object.fromEntries(Object.keys(STRATEGIES).map(strategy => [strategy, createLedger()]));
  let evaluated = 0;
  for (const bar of bars) {
    const series = {};
    for (const [interval, history] of Object.entries(frames)) {
      let end = cursors[interval];
      while (end < history.length && history[end].closeTime <= bar.closeTime) end++;
      cursors[interval] = end;
      series[interval] = history.slice(Math.max(0, end - 120), end);
    }
    const result = analyze(series);
    if (!result) continue;
    evaluated++;
    for (const [strategy, ledger] of Object.entries(ledgers)) {
      advance(ledger, symbol, bar);
      const signal = result.signals.find(candidate => candidate.strategy === strategy);
      if (signal) openTrade(ledger, symbol, signal);
    }
  }
  if (!evaluated) throw new Error('Historial insuficiente. Se requieren al menos 40 velas completas de una hora.');
  return { evaluated, ledgers };
}

export function summarize(trades) {
  return trades.reduce((summary, trade) => {
    summary.net += trade.net;
    summary.fees += trade.fee;
    if (trade.net > 0) summary.wins++;
    else if (trade.net < 0) summary.losses++;
    else summary.even++;
    return summary;
  }, { net: 0, fees: 0, wins: 0, losses: 0, even: 0 });
}
