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
  for (let index = 1; index < bars.length; index++) {
    const bar = bars[index];
    const previous = bars[index - 1];
    const delta = bar.close - previous.close;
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
    last, fast, slow, macd: ema12 - ema26, histogram: ema12 - ema26 - signal,
    rsi: loss ? 100 - 100 / (1 + gain / loss) : gain ? 100 : 50,
    atr, trend: Math.sign(fast - slow), relativeVolume: avgVolume ? last.volume / avgVolume : 0,
    support: Math.min(...range.map(bar => bar.low)), resistance: Math.max(...range.map(bar => bar.high)),
  };
}

export function analyze(series) {
  const frames = Object.fromEntries(Object.keys(PERIODS).map(interval => [interval, indicators(series[interval])]));
  if (Object.values(frames).some(frame => !frame)) return null;
  const { last, fast, slow, support, resistance, rsi, histogram, atr, relativeVolume } = frames['1m'];
  const votes = ['5m', '15m', '1h'].map(interval => frames[interval].trend);
  const signals = [];
  if (atr <= 0) return { frames, signals };
  for (const side of [1, -1]) {
    const bullish = side === 1;
    const trigger = bullish ? resistance : support;
    const opposite = bullish ? support : resistance;
    const extreme = bullish ? last.low : last.high;
    const aligned = votes.filter(vote => vote === side).length;
    const momentum = histogram * side > 0;
    const large = aligned === 3 && momentum && relativeVolume >= 1.2 &&
      (bullish ? rsi >= 52 && rsi <= 75 : rsi >= 25 && rsi <= 48);
    const candidates = {
      breakout: (last.close - trigger) * side > 0 && momentum && relativeVolume >= 1,
      pullback: aligned >= 2 && (fast - slow) * side > 0 && (extreme - fast) * side <= 0 &&
        (last.close - fast) * side > 0 && (last.close - last.open) * side > 0,
      reversal: (extreme - opposite) * side < 0 && (last.close - opposite) * side > 0 &&
        (last.close - last.open) * side > 0,
    };
    for (const strategy of Object.keys(STRATEGIES)) {
      if (candidates[strategy]) signals.push({ strategy, side, large, atr, time: last.openTime });
    }
  }
  return { frames, signals };
}

export function aggregate(bars, interval) {
  const period = PERIODS[interval];
  const result = [];
  for (let index = 0; index < bars.length;) {
    const start = bars[index].openTime;
    if (start % period !== 0) {
      index++;
      continue;
    }
    const count = period / MINUTE;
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
