import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MINUTE } from '../src/analysis.mjs';
import { COST_STRESS, FEE_RATE, settlement, STAKE, structuralEntry } from '../src/execution.mjs';
import { DAY, historicalDemo } from '../src/feed.mjs';
import { advanceResearch, createLedger, openTrade } from '../src/simulation.mjs';
import { runStrategyLab } from '../src/strategy-lab.mjs';
import { priorStudyCutoff, STUDY_CAPITAL, STUDY_WARMUP_DAYS, structuralRegime,
  structuralSignals, structuralWindows } from '../src/structure-study.mjs';

const CUT = Date.UTC(2026, 8, 1);
const SYMBOL = 'BTCUSDT';

function closeTo(actual, expected) {
  assert.ok(Math.abs(actual - expected) < 1e-9, String(actual) + ' != ' + expected);
}

test('el horizonte se divide en dos periodos nuevos y rechaza cualquier solapamiento', async () => {
  assert.equal(priorStudyCutoff('2026-09-01'), CUT);
  assert.throws(() => priorStudyCutoff('2026-02-30'), /corte UTC/);
  assert.throws(() => priorStudyCutoff(''), /corte UTC/);
  const { 1: a, 2: b } = structuralWindows(CUT, CUT + 90 * DAY, 90, CUT);
  assert.equal(a.from, CUT);
  assert.equal(a.until, CUT + 45 * DAY);
  assert.equal(b.from, a.until);
  assert.equal(b.until, CUT + 90 * DAY);
  assert.throws(() => structuralWindows(CUT - DAY, CUT + 29 * DAY, 30, CUT), /posteriores/);
  const paths = [];
  await assert.rejects(historicalDemo(SYMBOL, 30, { earliestEvaluation: CUT, request: async path => {
    paths.push(path);
    return { serverTime: CUT + 29 * DAY };
  } }), /después del corte anterior/);
  assert.deepEqual(paths, ['/api/v3/time']);
});

test('identifica rebote, barrido recuperado y retroceso sobre estructuras distintas', () => {
  const context = { resistance: 108, fast: 103, slow: 101, atr: 2 };
  assert.equal(structuralRegime(context), 'alcista');
  assert.equal(structuralRegime({ ...context, fast: 99 }), 'bajista');
  assert.equal(structuralRegime({ ...context, fast: 101.1 }), 'lateral');
  const base = { last: { open: 100, close: 101, low: 99.1 }, previous: { close: 102 },
    priorFast: 100.5, fast: 101, slow: 100, priorAtr: 1, support: 99, resistance: 102, relativeVolume: 1.2 };
  for (const interval of ['15m', '1h']) {
    const signals = structuralSignals(base, context, interval, 'alcista', CUT);
    assert.deepEqual(signals.map(s => s.strategy).sort(), ['pullback', 'support']);
    assert.ok(signals.every(s => s.plan.target === 102 && s.plan.targetSource === 'resistencia previa'));
    assert.deepEqual(structuralSignals(base, context, interval, 'bajista', CUT).map(s => s.strategy), ['support']);
    const swept = { ...base, last: { ...base.last, low: 98.6 } };
    assert.deepEqual(structuralSignals(swept, context, interval, 'lateral', CUT).map(s => s.strategy), ['reversal']);
    assert.deepEqual(structuralSignals({ ...base, relativeVolume: .8 }, context, interval, 'lateral', CUT), []);
  }
});

test('coste de equilibrio y estrés, capital fijo y excursión sin la vela de salida', () => {
  const thin = structuralEntry(100, { stop: 99, target: 100.27 });
  assert.ok(thin.targetNet > 0 && thin.stressedTargetNet < 0);
  assert.ok(thin.expectedMoveBps > thin.breakEvenMoveBps);
  assert.ok(thin.expectedMoveBps < thin.stressedBreakEvenMoveBps);
  assert.equal(structuralEntry(102, { stop: 98, target: 101 }), null);

  const ledger = createLedger();
  function schedule(time, target, cash) {
    openTrade(ledger, SYMBOL, { time, side: 1, atr: 1, strategy: 'support',
      plan: { stop: 98, target, confirmationPrice: 99.9 } });
    advanceResearch(ledger, SYMBOL, { openTime: time + MINUTE, closeTime: time + 2 * MINUTE - 1,
      open: 100, low: 99, high: 100.1, close: 100 }, cash);
  }
  schedule(CUT, 102, STAKE);
  assert.equal(ledger.capitalRejected, 1);
  schedule(CUT + 2 * MINUTE, 100.27, STUDY_CAPITAL);
  assert.equal(ledger.lastRejected.reason, 'beneficio/riesgo neto inferior a 2:1');
  assert.equal(ledger.entries, 0);

  const committed = STAKE * (1 + FEE_RATE);
  schedule(CUT + 4 * MINUTE, 105, committed);
  assert.equal(ledger.entries, 1);
  const exit = advanceResearch(ledger, SYMBOL, { openTime: CUT + 6 * MINUTE, closeTime: CUT + 7 * MINUTE - 1,
    open: 100, low: 99, high: 180, close: 150 }, 0);
  closeTo(exit.quantity * exit.entry, STAKE);
  closeTo(exit.exit, 105);
  closeTo(exit.fee, .01 + exit.quantity * 105 * FEE_RATE);
  closeTo(exit.referenceGross - exit.slippageCost - exit.fee, exit.net);
  closeTo(exit.stressNet, settlement(100 * (1 + COST_STRESS.slippage), 105, 1, COST_STRESS.feeRate).net);
  assert.ok(exit.stressNet < exit.net);
  assert.equal(exit.excursionBars, 1);
  closeTo(exit.mfeNet, settlement(exit.entry, 100.1 * (1 - .0002), 1).net);
});

function fixture(days) {
  const evaluatedFrom = CUT;
  const start = CUT - STUDY_WARMUP_DAYS * DAY;
  const bars = Array.from({ length: (days + STUDY_WARMUP_DAYS) * 1440 }, (_, index) => {
    const openTime = start + index * MINUTE;
    const phase = index % 8640;
    const close = 120 + (phase < 2880 ? phase * .03 : phase < 5760 ? (5760 - phase) * .03 : 0) +
      2 * Math.sin(index / 75);
    const special = index % 60 === 59;
    return { openTime, closeTime: openTime + MINUTE - 1, open: close - .1, close,
      high: close + .25, low: close - (special ? 1.6 : .35), volume: special ? 140 : 40 };
  });
  return { bars, evaluatedFrom, end: CUT + days * DAY };
}

test('90 días nuevos: seis variantes Spot, capital reconciliado y tres regímenes observados', async () => {
  const history = fixture(90);
  const report = await runStrategyLab(SYMBOL, history, 90, { previousCutoff: CUT });
  assert.deepEqual(report.segments.map(window => window.evaluated), [129600, 64800, 64800]);
  assert.equal(report.models.length, 6);
  assert.ok(report.models.every(model => model.side === 1 && model.mode === 'spot'));
  const [full, first, second] = report.segments;
  assert.equal(first.until, second.from);
  assert.equal(report.capital, STUDY_CAPITAL);
  assert.equal(report.stressUsesSameReferenceFills, true);
  assert.deepEqual(Object.keys(full.regimeMinutes).sort(), ['alcista', 'bajista', 'lateral']);
  assert.ok(Object.values(full.runs).some(run => run.count > 0));
  for (const window of report.segments) for (const run of Object.values(window.runs)) {
    closeTo(run.endingCash, STUDY_CAPITAL + run.net);
    closeTo(run.referenceGross - run.slippageCost - run.fees, run.net);
    assert.ok(run.minFreeCash >= 0 && run.maxCommitted <= 10.01);
    assert.ok(run.trades.every(t => t.time >= window.from && t.closed < window.until && t.stressNet <= t.net));
  }
});

test('cambiar las velas de la segunda validación no afecta el primer tramo', async () => {
  const old = fixture(30);
  const split = CUT + 15 * DAY;
  const updated = { ...old, bars: old.bars.map(bar => bar.openTime < split ? bar : { ...bar, volume: bar.volume * 2 }) };
  const first = await runStrategyLab(SYMBOL, old, 30, { previousCutoff: CUT });
  const second = await runStrategyLab(SYMBOL, updated, 30, { previousCutoff: CUT });
  assert.notEqual(first.inputSha256, second.inputSha256);
  assert.deepEqual(first.segments[1], second.segments[1]);
});
