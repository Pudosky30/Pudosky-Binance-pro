import { candle, MINUTE, SYMBOLS } from './analysis.mjs';
import { DAY, demoGet, historicalDemo, HistoryCoverageError } from './feed.mjs';
import { STUDY_WARMUP_DAYS } from './structure-study.mjs';

export const ARCHIVE_CUTOFF = Date.UTC(2026, 8, 5);
const LOOKUP_FROM = Date.UTC(2017, 0, 1);
const MAX_CANDIDATES = 20;
const DEMO_KLINES = 'https://demo-api.binance.com/api/v3/klines';

// These reports describe the input range, including pre-roll when its length is known.
export function rangeFromReport(report, file) {
  const knownLab = ['laboratorio-demospot-1', 'estructura-demospot-1', 'archivo-demospot-1'];
  const supported = report?.source === DEMO_KLINES && (typeof report.rules === 'string' || knownLab.includes(report.lab));
  if (!supported || !SYMBOLS.includes(report.symbol)) throw new Error('Informe DEMO de PUDOSKY no reconocido: ' + file);
  const warmup = report.warmupBars ?? (report.warmupDays != null ? report.warmupDays * 1440 :
    report.lab === 'laboratorio-demospot-1' ? 5 * 1440 : null);
  if (!Number.isSafeInteger(report.start) || !Number.isSafeInteger(report.end) ||
      !Number.isSafeInteger(warmup) || warmup < 0 || report.start >= report.end) {
    throw new Error('Fechas o calentamiento no verificables en ' + file);
  }
  return { from: report.start - warmup * MINUTE, until: report.end, symbol: report.symbol,
    source: file, inputSha256: report.inputSha256 ?? null };
}

function parseDay(value) {
  const stamp = Date.parse(value + 'T00:00:00Z');
  return /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(stamp) &&
    new Date(stamp).toISOString().slice(0, 10) === value ? stamp : NaN;
}

export function rangesFromText(text) {
  return text.trim().split(/\r?\n/).filter(line => line.trim()).map((line, index) => {
    const fields = line.trim().split(',').map(value => value.trim());
    const [from, until] = fields.map(parseDay);
    if (fields.length !== 2 || !(until > from) || from <= 0) {
      throw new Error('Intervalo UTC inválido en la línea ' + (index + 1) + '. Usa AAAA-MM-DD,AAAA-MM-DD (fin excluido).');
    }
    return { from, until, source: 'declaración manual ' + (index + 1) };
  });
}

export function unusedGaps(records, firstOpen, cutoff = ARCHIVE_CUTOFF) {
  const sorted = records.map(({ from, until }) => {
    if (![from, until].every(Number.isSafeInteger) || from <= 0 || until <= from) {
      throw new Error('El registro de periodos previos contiene fechas inválidas');
    }
    // Exclude any UTC day touched by a prior evaluation or its recorded warm-up.
    return { from: Math.floor(from / DAY) * DAY, until: Math.ceil(until / DAY) * DAY };
  }).sort((a, b) => a.from - b.from);
  const gaps = [];
  let start = Math.ceil(firstOpen / DAY) * DAY;
  for (const range of sorted) {
    if (range.until <= start) continue;
    if (range.from >= cutoff || start >= cutoff) break;
    if (range.from > start) gaps.push({ from: start, until: range.from });
    start = Math.max(start, range.until);
  }
  if (start < cutoff) gaps.push({ from: start, until: cutoff });
  return gaps.reverse();
}

export async function findHistoricalArchive(symbol, days, records, {
  request = demoGet, signal, onProgress,
} = {}) {
  if (!SYMBOLS.includes(symbol) || ![30, 90].includes(days) || !Array.isArray(records) || !records.length) {
    throw new Error('Selecciona 30 o 90 días y registra los periodos DEMO ya usados antes de buscar');
  }
  const totalDays = days + STUDY_WARMUP_DAYS;
  const possible = unusedGaps(records, LOOKUP_FROM).filter(gap => gap.until - gap.from >= totalDays * DAY);
  if (!possible.length) throw new Error('El registro anterior no deja un hueco suficiente antes del 5 de septiembre de 2026');
  const before = possible[0].until;
  const first = await request('/api/v3/klines', { symbol, interval: '1m', startTime: LOOKUP_FROM,
    endTime: before - 1, limit: 1 }, signal);
  if (!Array.isArray(first) || first.length > 1) throw new Error('Respuesta DEMO inválida al consultar el primer dato');
  if (!first.length) throw new Error('Binance DEMO no devolvió velas antes del corte disponible');
  const firstOpen = candle(first[0], '1m').openTime;
  if (firstOpen < LOOKUP_FROM || firstOpen >= before) throw new Error('Primera vela DEMO fuera del rango solicitado');

  const rejected = [];
  for (const gap of unusedGaps(records, firstOpen)) {
    let until = gap.until;
    while (until - gap.from >= totalDays * DAY) {
      if (rejected.length >= MAX_CANDIDATES) {
        throw new Error('Se alcanzó el límite de búsqueda tras encontrar huecos de cobertura en Binance DEMO');
      }
      const from = until - days * DAY;
      onProgress?.({ candidate: { from, until }, attempt: rejected.length + 1 });
      try {
        const history = await historicalDemo(symbol, days, {
          endDate: new Date(until).toISOString().slice(0, 10), warmupDays: STUDY_WARMUP_DAYS, signal, request,
          retainOriginal: true,
          onProgress: (downloaded, total) => onProgress?.({ downloaded, total }),
        });
        return { history, archive: { cutoff: ARCHIVE_CUTOFF, scanStart: LOOKUP_FROM, firstOpen,
          declaredRanges: records, selected: { from, until, warmupFrom: history.bars[0].openTime }, rejected } };
      } catch (error) {
        if (!(error instanceof HistoryCoverageError)) throw error;
        rejected.push({ from, until, missingAt: error.missingAt });
        until = Math.floor(error.missingAt / DAY) * DAY;
      }
    }
  }
  throw new Error('No se encontró un periodo anterior sin solapamientos con suficientes velas DEMO continuas');
}
