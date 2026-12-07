import { MINUTE, PERIODS } from './analysis.mjs';
import { DAY } from './feed.mjs';
import { MAX_BARS } from './execution.mjs';

export const STUDY_CAPITAL = 100;
export const STUDY_WARMUP_DAYS = 20;
export const STUDY_INTERVALS = Object.freeze(['15m', '1h']);
export const STUDY_CONTEXT = 4 * PERIODS['1h'];
export const STUDY_RULES = Object.freeze({
  wickATR: 0.2, reclaimATR: 0.1, supportToleranceATR: 0.2, stopBufferATR: 0.15,
  minimumStopATR: 0.75, targetCapATR: 3, emaSeparationATR: 0.1, minimumRelativeVolume: 1,
});
export const STRUCTURAL_MODELS = STUDY_INTERVALS.flatMap(interval =>
  Object.entries({ reversal: 'Falsa ruptura', pullback: 'Retroceso', support: 'Rebote en soporte' })
    .map(([strategy, name]) => ({ interval, strategy, name, side: 1, mode: 'spot', key: interval + ':' + strategy + ':1' })));

export const ARCHIVE_RULES = Object.freeze({ breakoutATR: 0.15, breakoutVolume: 1.2, impulseVolume: 1.5, impulseBodyATR: 0.5 });
export const ARCHIVE_MODELS = [...STRUCTURAL_MODELS, ...STUDY_INTERVALS.flatMap(interval =>
  Object.entries({ breakout: 'Ruptura directa', trend: 'Inicio de tendencia',
    retest: 'Rebote sobre resistencia superada', volume: 'Impulso con volumen' })
    .map(([strategy, name]) => ({ interval, strategy, name, side: 1, mode: 'spot', key: interval + ':' + strategy + ':1' })))];

export function priorStudyCutoff(date) {
  const stamp = Date.parse(date + 'T00:00:00Z');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date ?? '') || !Number.isFinite(stamp) ||
      new Date(stamp).toISOString().slice(0, 10) !== date || stamp <= 0) {
    throw new Error('Ingresa el corte UTC excluido del informe anterior');
  }
  return stamp;
}

export function structuralWindows(from, until, days, previousCutoff) {
  if (![30, 90].includes(days) || until - from !== days * DAY || from % DAY || until % DAY ||
      !Number.isSafeInteger(previousCutoff) || previousCutoff <= 0 || previousCutoff % DAY ||
      from < previousCutoff) {
    throw new Error('El estudio requiere 30 o 90 días UTC completos posteriores al corte anterior');
  }
  const split = from + days / 2 * DAY;
  return [{ id: 'historial completo', from, until }, { id: 'validación 1', from, until: split },
    { id: 'validación 2', from: split, until }];
}

export function structuralRegime(frame) {
  const separation = frame.fast - frame.slow;
  if (Math.abs(separation) <= STUDY_RULES.emaSeparationATR * frame.atr) return 'lateral';
  return separation > 0 ? 'alcista' : 'bajista';
}

export function structuralSignals(frame, context, interval, regime, time, archivePrior) {
  const { last, previous, priorFast, priorAtr: atr, support, resistance, relativeVolume } = frame;
  const rule = STUDY_RULES;
  if (!(atr > 0 && last.close > last.open && relativeVolume >= rule.minimumRelativeVolume)) return [];
  const confirmed = {
    reversal: last.low <= support - rule.wickATR * atr &&
      last.close >= support + rule.reclaimATR * atr && last.close < resistance,
    pullback: regime === 'alcista' && frame.fast > frame.slow &&
      previous.close > priorFast && last.low > support && last.low <= priorFast &&
      last.close >= priorFast + rule.reclaimATR * atr,
    support: previous.close > support && last.low >= support && last.low <= support + rule.supportToleranceATR * atr &&
      last.close >= support + rule.reclaimATR * atr && last.close < resistance,
  };
  if (archivePrior) {
    const priorLevel = archivePrior.resistance;
    const momentum = frame.histogram > 0;
    Object.assign(confirmed, {
      breakout: momentum && last.close >= resistance + ARCHIVE_RULES.breakoutATR * atr &&
        relativeVolume >= ARCHIVE_RULES.breakoutVolume,
      trend: regime === 'alcista' && momentum && structuralRegime(frame) === 'alcista' &&
        structuralRegime(archivePrior) !== 'alcista',
      retest: previous.close >= priorLevel + ARCHIVE_RULES.breakoutATR * atr &&
        Math.abs(last.low - priorLevel) <= rule.supportToleranceATR * atr &&
        last.close >= priorLevel + rule.reclaimATR * atr,
      volume: momentum && relativeVolume >= ARCHIVE_RULES.impulseVolume &&
        last.close - last.open >= ARCHIVE_RULES.impulseBodyATR * atr && last.close > previous.close,
    });
  }
  const cap = last.close + rule.targetCapATR * atr;
  const barriers = [resistance, context.resistance].filter(price => price > last.close);
  const obstacle = barriers.length ? Math.min(...barriers) : Infinity;
  const target = Math.min(cap, obstacle);
  return Object.entries(confirmed).filter(([, accepted]) => accepted).map(([strategy]) => {
    const anchor = {
      support, reversal: last.low, pullback: last.low,
      breakout: resistance, retest: archivePrior?.resistance, trend: last.low, volume: last.low,
    }[strategy];
    const confirmationPrice = {
      support: support + rule.reclaimATR * atr, reversal: support + rule.reclaimATR * atr,
      pullback: priorFast + rule.reclaimATR * atr, breakout: resistance + ARCHIVE_RULES.breakoutATR * atr,
      retest: archivePrior?.resistance + rule.reclaimATR * atr, trend: frame.fast,
      volume: Math.max(previous.close, last.open + ARCHIVE_RULES.impulseBodyATR * atr),
    }[strategy];
    const stop = Math.min(anchor - rule.stopBufferATR * atr,
      last.close - rule.minimumStopATR * atr);
    return { strategy, side: 1, interval, time, regime, atr, maxBars: MAX_BARS * PERIODS[interval] / MINUTE,
      plan: { stop, stopAnchor: anchor, target, confirmationPrice,
        confirmationCeiling: strategy === 'support' || strategy === 'reversal' ? resistance : null,
        targetSource: target === obstacle ? 'resistencia previa' : 'límite ATR',
        signalClose: last.close, support, resistance, contextResistance: context.resistance,
        volumeRelative: relativeVolume, ...(strategy === 'retest' ? { priorResistance: archivePrior.resistance } : {}) } };
  });
}
