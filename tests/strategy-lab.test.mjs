import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MINUTE } from '../src/analysis.mjs';
import { DAY } from '../src/feed.mjs';
import { advance, advanceResearch, createLedger, openTrade } from '../src/simulation.mjs';
import { labWindows, runStrategyLab, signP } from '../src/strategy-lab.mjs';

const END = Date.UTC(2026, 11, 5);
const SYMBOL = 'BTCUSDT';

function historicalFixture(days) {
  const evaluatedFrom = END - days * DAY;
  const start = evaluatedFrom - 5 * DAY;
  const bars = Array.from({ length: (days + 5) * 1440 }, (_, index) => {
    const openTime = start + index * MINUTE;
    const phase = index % 5760;
    const up = phase < 2880;
    const base = 120 + (up ? phase : 5760 - phase) * .035;
    const burst = index % 100 === 10;
    const close = base + (up ? 1 : -1) * (burst ? 2 : .02);
    return { openTime, closeTime: openTime + MINUTE - 1, open: base, high: Math.max(base, close) + .8,
      low: Math.min(base, close) - .8, close, volume: burst ? 150 : 40 };
  });
  return { bars, evaluatedFrom, end: END };
}

test('el laboratorio sigue operando tras tres pérdidas y la protección de ejecución las detiene', () => {
  const execution = createLedger();
  const research = createLedger();
  for (let index = 0; index < 5; index++) {
    const time = END + index * MINUTE * 2;
    const signal = { time, side: 1, atr: 1, strategy: 'breakout' };
    const bar = { openTime: time + MINUTE, closeTime: time + 2 * MINUTE - 1, open: 100, high: 100, low: 96, close: 98 };
    assert.equal(openTrade(execution, SYMBOL, signal), index < 3);
    assert.equal(openTrade(research, SYMBOL, signal), true);
    advance(execution, SYMBOL, bar);
    advanceResearch(research, SYMBOL, bar);
  }
  assert.equal(execution.halt, 'Tres pérdidas consecutivas');
  assert.equal(execution.trades.length, 3);
  assert.equal(research.halt, null);
  assert.equal(research.trades.length, 5);
  assert.deepEqual(execution.trades, research.trades.slice(0, 3));
});

test('la prueba de signos excluye empates y exige evidencia direccional', () => {
  assert.equal(signP([0, 0, 0]), 1);
  assert.equal(signP([1, 2, 3, 0]), 1 / 8);
  assert.equal(signP([-1, -2, 0]), 1);
  assert.equal(signP([1, -2]), .75);
});

test('laboratorio de 90 días: cobertura, modalidades, referencias y cuentas auditables', async () => {
  const history = historicalFixture(90);
  const report = await runStrategyLab(SYMBOL, history, 90);
  assert.equal(report.models.length, 36);
  assert.equal(report.model.researchLossPause, false);
  assert.equal(report.model.liveLossPause, 3);
  assert.equal(report.tuned, false);
  assert.match(report.inputSha256, /^[a-f0-9]{64}$/);
  assert.deepEqual(report.segments.map(segment => segment.evaluated), [90, 45, 22, 23].map(x => x * 1440));
  for (const segment of report.segments) {
    assert.equal(segment.benchmarks.cash.net, 0);
    assert.ok(segment.benchmarks.buyAndHold.fees > 0);
    assert.ok(Number.isFinite(segment.benchmarks.buyAndHold.maxDrawdown));
    let spotCount = 0, shortCount = 0;
    for (const model of report.models) {
      const run = segment.runs[model.key];
      assert.equal(run.count, run.wins + run.losses + run.even);
      assert.ok(Math.abs(run.gross - run.fees - run.net) < 1e-9);
      assert.ok(Math.abs(run.dailyNet.at(-1) - run.net) < 1e-9);
      assert.ok(run.maxDrawdown >= 0 && run.maxTradeLoss >= 0);
      assert.equal(Object.values(run.byRegime).reduce((sum, regime) => sum + regime.count, 0), run.count);
      if (run.losingNetAbsolute > 0) assert.equal(run.profitFactor, run.winningNet / run.losingNetAbsolute);
      else assert.equal(run.profitFactor, null);
      for (const trade of run.trades) {
        assert.equal(trade.side, model.mode === 'spot' ? 1 : -1);
        assert.ok(trade.time >= segment.from && trade.closed < segment.until);
        assert.equal(trade.openTime, trade.time + MINUTE);
      }
      if (model.mode === 'spot') spotCount += run.count;
      else shortCount += run.count;
    }
    assert.ok(spotCount > 0 && shortCount > 0);
  }
  const hypothetical = report.decisions.filter(decision => decision.status.includes('Hipotética'));
  assert.equal(hypothetical.length, 18);
  assert.ok(hypothetical.every(decision => !decision.retained));
});

test('modificar la segunda validación no altera las operaciones ni métricas de los tramos anteriores', async () => {
  const history = historicalFixture(30);
  const original = await runStrategyLab(SYMBOL, history, 30);
  const cut = labWindows(history.evaluatedFrom, history.end, 30).at(-1).from;
  const mutated = { ...history, bars: history.bars.map(bar => bar.openTime < cut ? bar :
    { ...bar, open: bar.open * 2, high: bar.high * 2, low: bar.low * 2, close: bar.close * 2 }) };
  const changed = await runStrategyLab(SYMBOL, mutated, 30);
  assert.notEqual(changed.inputSha256, original.inputSha256);
  assert.deepEqual(changed.segments.slice(1, 3), original.segments.slice(1, 3));
  assert.notEqual(changed.segments[3].benchmarks.buyAndHold.fees, 0);
});
