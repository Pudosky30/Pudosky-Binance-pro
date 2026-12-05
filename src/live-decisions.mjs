import { aggregate, indicators, MINUTE, PERIODS } from './analysis.mjs';
import { reviewEntry } from './execution.mjs';
import { MAX_DELAY } from './feed.mjs';
import { STUDY_CONTEXT, STUDY_INTERVALS, structuralRegime, structuralSignals } from './structure-study.mjs';

export function aligned(series) {
  const boundary = series['1m'].at(-1)?.closeTime + 1;
  return Object.entries(series).every(([interval, bars]) =>
    bars.at(-1)?.closeTime + 1 === Math.floor(boundary / PERIODS[interval]) * PERIODS[interval]);
}

export function livePlans(series) {
  if (!aligned(series)) return null;
  const minute = series['1m'].at(-1);
  const higher = aggregate(series['1h'], STUDY_CONTEXT, PERIODS['1h']);
  const context = indicators(higher.slice(-120));
  if (!context || context.last.closeTime + 1 !== Math.floor((minute.closeTime + 1) / STUDY_CONTEXT) * STUDY_CONTEXT) {
    return null;
  }
  const regime = structuralRegime(context);
  const previous = indicators(higher.slice(-121, -1));
  const previousRegime = previous ? structuralRegime(previous) : null;
  const plans = [];
  for (const interval of STUDY_INTERVALS) {
    const bars = series[interval];
    if (bars.at(-1).closeTime !== minute.closeTime) continue;
    const frame = indicators(bars.slice(-120));
    const prior = indicators(bars.slice(-121, -1));
    if (frame && prior) plans.push(...structuralSignals(frame, context, interval, regime, minute.openTime, prior));
  }
  return { regime, previousRegime, plans, boundary: minute.closeTime + 1 };
}

export function assessLive(candidate, quote, riskBlocked) {
  if (riskBlocked) return { allowed: false, reason: 'protección de riesgo activa' };
  if (!quote || ![quote.checkedAt, quote.eventTime, quote.price].every(Number.isFinite) ||
      quote.price <= 0 || quote.eventTime < quote.openTime ||
      quote.checkedAt - quote.eventTime > MAX_DELAY || quote.eventTime - quote.checkedAt > 2_000) {
    return { allowed: false, reason: 'sin precio de entrada fresco y sincronizado' };
  }
  if (quote.openTime !== candidate.time + MINUTE || quote.checkedAt < quote.openTime ||
      quote.checkedAt >= quote.openTime + MINUTE) return { allowed: false, reason: 'fuera de la ventana de entrada' };
  return reviewEntry(quote.price, candidate.plan);
}
