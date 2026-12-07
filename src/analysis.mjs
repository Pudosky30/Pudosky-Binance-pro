import { coversCosts, levels } from './execution.mjs';

export const MINUTE = 60_000;
export const PERIODS = Object.freeze({ '1m': MINUTE, '5m': 5 * MINUTE, '15m': 15 * MINUTE, '1h': 60 * MINUTE });
export const SYMBOLS = Object.freeze(['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT']);
export const STRATEGIES = Object.freeze({
  breakout: 'Ruptura', pullback: 'Retroceso', reversal: 'Falsa ruptura',
});
export const WARMUP = 40;

export function candle(row, interval) {
  if (!Array.isArray(row) || row.length < 7 || !PERIODS[interval]) throw new Error('Formato de vela inválido');
  const fields = row.slice(0, 7);
  if (fields.some(v => typeof v !== 'number' && (typeof v !== 'string' || !v.trim()))) {
    throw new Error('Campo de vela inválido');
  }
  const [openTime, open, high, low, close, volume, closeTime] = fields.map(Number);
  if (![openTime, open, high, low, close, volume, closeTime].every(Number.isFinite) ||
      !Number.isSafeInteger(openTime) || openTime < 0 || openTime % PERIODS[interval] !== 0 ||
      closeTime !== openTime + PERIODS[interval] - 1 || low <= 0 || volume < 0 ||
      low > Math.min(open, close) || high < Math.max(open, close)) {
    throw new Error('Vela con tiempo, precios o volumen inválidos');
  }
  return { openTime, open, high, low, close, volume, closeTime };
}

export function validateSeries(bars, interval) {
  if (bars.some((bar, index) => index && bar.openTime - bars[index - 1].openTime !== PERIODS[interval])) {
    throw new Error('Historial con huecos, duplicados o velas fuera de orden');
  }
  return bars;
}

export function indicators(bars) {
  if (bars.length < WARMUP) return null;
  const first = bars[0];
  let fast = first.close, slow = fast, ema12 = fast, ema26 = fast;
  let signal = 0, gain = 0, loss = 0, atr = first.high - first.low;
  let priorFast, priorAtr;
  for (let index = 1; index < bars.length; index++) {
    const bar = bars[index];
    const previous = bars[index - 1];
    const delta = bar.close - previous.close;
    priorFast = fast;
    priorAtr = atr;
    fast += (bar.close - fast) * 2 / 10;
    slow += (bar.close - slow) * 2 / 22;
    ema12 += (bar.close - ema12) * 2 / 13;
    ema26 += (bar.close - ema26) * 2 / 27;
    signal += (ema12 - ema26 - signal) * 2 / 10;
    gain += (Math.max(0, delta) - gain) / 14;
    loss += (Math.max(0, -delta) - loss) / 14;
    const range = Math.max(bar.high - bar.low, Math.abs(bar.high - previous.close), Math.abs(bar.low - previous.close));
    atr += (range - atr) / 14;
  }
  const last = bars.at(-1);
  const range = bars.slice(-21, -1);
  const avgVolume = range.reduce((sum, bar) => sum + bar.volume, 0) / range.length;
  return {
    last, previous: bars.at(-2), fast, slow, priorFast, priorAtr, macd: ema12 - ema26, histogram: ema12 - ema26 - signal,
    rsi: loss ? 100 - 100 / (1 + gain / loss) : gain ? 100 : 50,
    atr, trend: Math.sign(fast - slow), relativeVolume: avgVolume ? last.volume / avgVolume : 0,
    support: Math.min(...range.map(bar => bar.low)), resistance: Math.max(...range.map(bar => bar.high)),
  };
}

export function analyze(series) {
  const frames = Object.fromEntries(Object.keys(PERIODS).map(interval => [interval, indicators(series[interval])]));
  if (Object.values(frames).some(frame => !frame)) return null;
  return classifySignals(frames);
}

export const AUDIT_RULESET = 'v9.3-auditoria-1';
export const FILTERS = Object.freeze({
  trendSpreadATR: 0.1, breakoutATR: 0.15, reversalWickATR: 0.2, reclaimATR: 0.1,
  breakoutVolume: 1.2, pullbackVolume: 1, reversalVolume: 1.15,
});

export function classifySignals(frames) {
  const { last, previous, fast, slow, priorFast, priorAtr: atr, support, resistance, rsi, histogram,
    relativeVolume } = frames['1m'];
  const higher = [frames['5m'], frames['15m'], frames['1h']];
  const trends = higher.map(frame => frame.atr > 0 &&
    Math.abs(frame.fast - frame.slow) >= FILTERS.trendSpreadATR * frame.atr ? frame.trend : 0);
  const signals = [];
  const rejected = [];
  if (!(atr > 0)) return { frames, signals, rejected };

  for (const side of [1, -1]) {
    const bullish = side === 1;
    const trigger = bullish ? resistance : support;
    const swept = bullish ? support : resistance;
    const extreme = bullish ? last.low : last.high;
    const body = (last.close - last.open) * side;
    const directional = (fast - slow) * side > 0;
    const momentum = histogram * side > 0;
    const trend = trends[0] === side && trends[1] === side && trends[2] !== -side;
    const reversalTrend = trends[1] === side && trends[2] !== -side && trends[0] !== -side;
    const barriers = higher.map(frame => (bullish ? frame.resistance : frame.support))
      .filter(level => (level - last.close) * side > 0);
    const room = barriers.length ? Math.min(...barriers.map(level => (level - last.close) * side)) : null;
    const prices = levels(last.close, side, atr);
    const enoughRoom = room === null || room >= (prices.target - last.close) * side;
    const checks = {
      breakout: (last.close - trigger) * side > 0 && [
        ['tendencia', trend], ['impulso', momentum && body > 0],
        ['cruce', (previous.close - trigger) * side <= 0 && (last.close - trigger) * side >= FILTERS.breakoutATR * atr],
        ['volumen', relativeVolume >= FILTERS.breakoutVolume],
      ],
      pullback: (extreme - priorFast) * side <= 0 && (last.close - priorFast) * side > 0 && [
        ['tendencia', trend && directional], ['estructura', (previous.close - priorFast) * side > 0 &&
          (extreme - swept) * side > 0 && body > 0],
        ['recuperación', (last.close - priorFast) * side >= FILTERS.reclaimATR * atr],
        ['volumen', relativeVolume >= FILTERS.pullbackVolume],
      ],
      reversal: (extreme - swept) * side < 0 && (last.close - swept) * side > 0 && [
        ['tendencia', reversalTrend],
        ['recuperación', (swept - extreme) * side >= FILTERS.reversalWickATR * atr &&
          (last.close - swept) * side >= FILTERS.reclaimATR * atr && (last.close - trigger) * side < 0 && body > 0],
        ['volumen', relativeVolume >= FILTERS.reversalVolume],
      ],
    };

    for (const [strategy, conditions] of Object.entries(checks)) {
      if (!conditions) continue;
      const reasons = [...conditions, ['nivel superior', enoughRoom], ['costes', coversCosts(prices, side)]]
        .filter(([, passed]) => !passed).map(([reason]) => reason);
      if (reasons.length) {
        rejected.push({ strategy, reasons });
        continue;
      }
      const large = trends.every(vote => vote === side) && momentum && relativeVolume >= 1.2 &&
        (bullish ? rsi >= 52 && rsi <= 75 : rsi >= 25 && rsi <= 48);
      signals.push({ strategy, side, large, atr, time: last.openTime, evidence: {
        trend5m: trends[0], trend15m: trends[1], trend1h: trends[2], relativeVolume,
        support, resistance, priorFast, room, rsi, histogram, referenceClose: last.close,
      } });
    }
  }
  return { frames, signals, rejected };
}

export function aggregate(bars, interval, sourcePeriod = MINUTE) {
  const period = typeof interval === 'number' ? interval : PERIODS[interval];
  const result = [];
  for (let index = 0; index < bars.length;) {
    const start = bars[index].openTime;
    if (start % period !== 0) {
      index++;
      continue;
    }
    const count = period / sourcePeriod;
    const group = bars.slice(index, index + count);
    if (group.length < count) break;
    const first = group[0];
    const last = group.at(-1);
    result.push({
      openTime: start, closeTime: last.closeTime, open: first.open, close: last.close,
      high: Math.max(...group.map(bar => bar.high)), low: Math.min(...group.map(bar => bar.low)),
      volume: group.reduce((sum, bar) => sum + bar.volume, 0),
    });
    index += count;
  }
  return result;
}
