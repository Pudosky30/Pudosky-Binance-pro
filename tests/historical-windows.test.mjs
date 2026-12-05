import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MINUTE } from '../src/analysis.mjs';
import { DAY } from '../src/feed.mjs';
import { ARCHIVE_CUTOFF, findHistoricalArchive, rangeFromReport, rangesFromText, unusedGaps } from '../src/historical-windows.mjs';
import { ARCHIVE_MODELS, STUDY_WARMUP_DAYS, structuralSignals } from '../src/structure-study.mjs';
import { runStrategyLab } from '../src/strategy-lab.mjs';
import { replayStudy } from '../src/replay-study.mjs';

const MARKET = 'BTCUSDT';
const FIRST = Date.UTC(2026, 0, 1);
const JULY = Date.UTC(2026, 6, 1);
const AUGUST = Date.UTC(2026, 7, 15);
const DEMO = 'https://demo-api.binance.com/api/v3/klines';

function mockArchive({ missing } = {}) {
  const requests = [];
  const request = async (path, params) => {
    requests.push({ path, ...params });
    if (path === '/api/v3/time') return { serverTime: ARCHIVE_CUTOFF + DAY };
    const rows = [];
    for (let t = Math.max(FIRST, params.startTime); t <= params.endTime && rows.length < params.limit; t += MINUTE) {
      if (t === missing) continue;
      const i = (t - FIRST) / MINUTE;
      const close = 150 + 12 * Math.sin(i / 1800) + Math.sin(i / 50);
      rows.push([t, close - .1, close + .25, close - .5, close, i % 60 === 59 ? 140 : 40, t + MINUTE - 1]);
    }
    return rows;
  };
  return { request, requests };
}

test('importa rangos y calentamiento de JSON y excluye cualquier día UTC tocado', () => {
  const used = rangeFromReport({
    source: DEMO, lab: 'estructura-demospot-1', symbol: MARKET, start: JULY + MINUTE,
    end: AUGUST + MINUTE, warmupDays: 20, inputSha256: 'fingerprint',
  }, 'informe.json');
  assert.equal(used.from, JULY - 20 * DAY + MINUTE);
  assert.equal(used.inputSha256, 'fingerprint');
  assert.deepEqual(unusedGaps([used], FIRST), [
    { from: AUGUST + DAY, until: ARCHIVE_CUTOFF }, { from: FIRST, until: JULY - 20 * DAY },
  ]);
  assert.equal(rangeFromReport({
    source: DEMO, lab: 'laboratorio-demospot-1', symbol: MARKET, start: JULY, end: AUGUST,
  }, 'anterior.json').from, JULY - 5 * DAY);
  assert.throws(() => rangeFromReport({ source: 'otro' }, 'incorrecto.json'), /no reconocido/);
  assert.throws(() => rangesFromText('2026-02-30,2026-03-04'), /inválido/);
  assert.deepEqual(rangesFromText('2026-07-01, 2026-08-15\n'), [{ from: JULY, until: AUGUST, source: 'declaración manual 1' }]);
});

test('selecciona el hueco más próximo que incluye el calentamiento sin solapamientos', async () => {
  const mock = mockArchive();
  const records = rangesFromText('2026-07-01,2026-08-15');
  const { history, archive } = await findHistoricalArchive(MARKET, 30, records, mock);
  assert.deepEqual(archive.selected, { from: JULY - 30 * DAY, until: JULY, warmupFrom: JULY - 50 * DAY });
  assert.ok(mock.requests.every(query => !query.endTime || query.endTime < ARCHIVE_CUTOFF));
  assert.equal(history.bars.length, 50 * 1440);
  const results = await runStrategyLab(MARKET, history, 30, { archive });
  assert.equal(results.lab, 'archivo-demospot-1');
  assert.equal(results.models.length, 14);
  assert.ok(results.models.every(model => model.mode === 'spot'));
  assert.deepEqual(results.segments.map(window => window.evaluated), [43200, 21600, 21600]);
  assert.equal(results.segments[1].until, results.segments[2].from);
  assert.ok(results.segments.every(window => window.until <= ARCHIVE_CUTOFF));
  assert.deepEqual(results.archive.declaredRanges, records);
  assert.equal(results.warmupDays, STUDY_WARMUP_DAYS);
  const original = { source: results.source, interval: '1m', symbol: MARKET,
    start: results.start, end: results.end, inputSha256: results.inputSha256, rows: history.originalRows };
  assert.equal((await replayStudy(JSON.parse(JSON.stringify(results)), original)).matched, true);
  const modified = [...original.rows];
  modified[0] = [...modified[0]];
  modified[0][5] += 1;
  await assert.rejects(replayStudy(results, { ...original, rows: modified }), /SHA-256/);
  await assert.rejects(runStrategyLab(MARKET, history, 30, {
    archive: { ...archive, declaredRanges: [...records, { from: archive.selected.from, until: archive.selected.until }] },
  }), /ventana DEMO libre/);
});

test('un hueco real de cobertura desplaza la búsqueda hacia un corte anterior sin rellenar velas', async () => {
  const missing = AUGUST + 8 * MINUTE;
  const mock = mockArchive({ missing });
  const { archive, history } = await findHistoricalArchive(MARKET, 30,
    rangesFromText('2026-01-01,2026-02-01'), mock);
  assert.equal(archive.rejected.length, 1);
  assert.equal(archive.rejected[0].missingAt, missing);
  assert.equal(archive.selected.until, AUGUST);
  assert.equal(history.bars.at(-1).closeTime, AUGUST - 1);
  assert.equal(history.bars.length, 50 * 1440);
});

test('sin registros o si DEMO devuelve HTTP 451 se detiene la búsqueda', async () => {
  let calls = 0;
  const failure = Object.assign(new Error('Binance DEMO HTTP 451'), { status: 451 });
  const opts = { request: async () => { calls++; throw failure; } };
  await assert.rejects(findHistoricalArchive(MARKET, 30, [], opts), /registra los periodos/);
  assert.equal(calls, 0);
  await assert.rejects(findHistoricalArchive(MARKET, 30, rangesFromText('2026-05-01,2026-06-01'), opts), failure);
  assert.equal(calls, 1);
});

test('las reglas añadidas necesitan confirmaciones y se acotan por resistencia conocida', () => {
  const frame = { last: { open: 100.8, close: 102, low: 100.7 }, previous: { close: 101 },
    priorFast: 100, fast: 102, slow: 101, priorAtr: 1, atr: 1, histogram: .3, support: 98,
    resistance: 101.5, relativeVolume: 1.6 };
  const context = { resistance: 103 };
  const prior = { resistance: 100.8, fast: 100, slow: 100, atr: 1 };
  assert.equal(ARCHIVE_MODELS.length, 14);
  const selected = structuralSignals(frame, context, '1h', 'alcista', JULY, prior);
  for (const strategy of ['breakout', 'trend', 'retest', 'volume']) {
    assert.ok(selected.some(signal => signal.strategy === strategy && signal.plan.target === 103));
  }
  assert.equal(structuralSignals(frame, context, '1h', 'alcista', JULY).length, 0);
  assert.equal(structuralSignals({ ...frame, relativeVolume: .7 }, context, '1h', 'alcista', JULY, prior).length, 0);
});
