import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MINUTE } from '../src/analysis.mjs';
import { FEE_RATE, reviewEntry, SLIPPAGE, STAKE, structuralEntry } from '../src/execution.mjs';
import { DemoFeed, MAX_DELAY } from '../src/feed.mjs';
import { assessLive, livePlans } from '../src/live-decisions.mjs';
import { advanceResearch, createLedger, openTrade } from '../src/simulation.mjs';
import { compareHorizons } from '../src/strategy-lab.mjs';
import { structuralSignals } from '../src/structure-study.mjs';

const start = Date.UTC(2026, 11, 1);
function bar(openTime, open = 100, close = 100, high = 100.5, low = 99.5) {
  return { openTime, closeTime: openTime + MINUTE - 1, open, high, low, close, volume: 5 };
}

test('rechaza la falsa ruptura de la auditoría cuando la apertura pierde el nivel confirmado', () => {
  const frame = { last: { open: 99.7, close: 100.3, low: 99.5 }, previous: { close: 100.1 },
    priorFast: 100.2, fast: 100.4, slow: 100.2, priorAtr: 1, support: 100, resistance: 102, relativeVolume: 1.3 };
  const [plan] = structuralSignals(frame, { resistance: 103 }, '1h', 'lateral', start - MINUTE)
    .filter(candidate => candidate.strategy === 'reversal');
  assert.equal(plan.plan.stopAnchor, 99.5);
  assert.equal(plan.plan.stop, 99.35);
  assert.equal(plan.plan.confirmationPrice, 100.1);
  const ledger = createLedger();
  openTrade(ledger, 'BTCUSDT', plan);
  advanceResearch(ledger, 'BTCUSDT', bar(start, 99.9), 100);
  assert.equal(ledger.entries, 0);
  assert.equal(ledger.lastRejected.reason, 'nivel de confirmación perdido');
});

test('el mínimo 2:1 se calcula con comisiones y deslizamiento netos', () => {
  const plan = { stop: 99, target: 105, confirmationPrice: 99.95 };
  const prices = structuralEntry(100, plan);
  const boundaryTarget = prices.entry * (1 + FEE_RATE + 2 * prices.riskNet / STAKE) / (1 - FEE_RATE);
  assert.equal(reviewEntry(100, { ...plan, target: boundaryTarget }).allowed, true);
  assert.equal(reviewEntry(100, { ...plan, target: boundaryTarget - .001 }).allowed, false);
  assert.equal(reviewEntry(100, { ...plan, target: 102 }).reason, 'beneficio/riesgo neto inferior a 2:1');
  assert.equal(reviewEntry(99.9, plan).reason, 'nivel de confirmación perdido');
  assert.equal(reviewEntry(100, { ...plan, confirmationCeiling: 100 }).allowed, false);
});

test('una cita vencida, cruzada de minuto o bloqueada por riesgo nunca habilita un plan', () => {
  const candidate = { time: start - MINUTE, plan: { stop: 99, target: 105, confirmationPrice: 100 } };
  const quote = { price: 100, openTime: start, eventTime: start + 1000, checkedAt: start + 1200 };
  assert.ok(assessLive(candidate, quote, false).allowed);
  assert.ok(!assessLive(candidate, quote, true).allowed);
  assert.ok(!assessLive(candidate, { ...quote, checkedAt: start + 1000 + MAX_DELAY + 1 }, false).allowed);
  assert.ok(!assessLive(candidate, { ...quote, checkedAt: start + MINUTE }, false).allowed);
  assert.ok(!assessLive(candidate, { ...quote, openTime: start - MINUTE }, false).allowed);
  assert.ok(!assessLive(candidate, { ...quote, eventTime: start - 1 }, false).allowed);
  assert.ok(!assessLive(candidate, null, false).allowed);
});

test('la cotización exige la vela en curso y nunca sustituye el precio con un cierre anterior', () => {
  const feed = new DemoFeed({});
  let now = start + 1000;
  feed.session = { ready: true, clock: { now: () => now } };
  for (const [interval, slot] of Object.entries(feed.slots.BTCUSDT)) {
    const step = { '1m': 1, '5m': 5, '15m': 15, '1h': 60 }[interval] * MINUTE;
    slot.closed.push({ closeTime: start - 1, openTime: start - step });
    slot.eventTime = now;
  }
  const slot = feed.slots.BTCUSDT['1m'];
  assert.equal(feed.entryQuote('BTCUSDT'), null);
  slot.live = bar(start);
  assert.equal(feed.entryQuote('BTCUSDT').price, 100);
  now += MAX_DELAY + 1;
  assert.equal(feed.entryQuote('BTCUSDT'), null);
});

test('el contexto de 4h para planes procede de horas completas cerradas', () => {
  const periods = { '1m': 1, '5m': 5, '15m': 15, '1h': 60 };
  const series = Object.fromEntries(Object.entries(periods).map(([id, minutes]) => [id,
    Array.from({ length: 480 }, (_, index) => {
      const close = 100 + index / 100;
      return { ...bar(start - (480 - index) * minutes * MINUTE, close, close, close + .05, close - .05),
        closeTime: start - (479 - index) * minutes * MINUTE - 1 };
    }),
  ]));
  assert.equal(livePlans(series).regime, 'alcista');
  const shortened = { ...series, '1h': series['1h'].slice(-120) };
  assert.equal(livePlans(shortened), null);
  series['15m'].pop();
  assert.equal(livePlans(series), null);
});

test('1h y 4h simulan los mismos planes, con idéntico tratamiento de stop, objetivo y comisiones', () => {
  const series = Array.from({ length: 240 }, (_, i) =>
    bar(start + i * MINUTE, 100, i < 60 ? 100 : 103, i < 90 ? 104.9 : 105.1, 99.5));
  const trade = { openTime: start, entry: 100 * (1 + SLIPPAGE), entryReference: 100, stop: 99, target: 105, side: 1 };
  const comparison = compareHorizons([trade, { ...trade, openTime: start + MINUTE }], series, start + 240 * MINUTE);
  assert.equal(comparison.count, 1);
  assert.equal(comparison.excludedAtCutoff, 1);
  assert.equal(comparison.paired[0]['1h'].reason, 'Tiempo máximo');
  assert.equal(comparison.paired[0]['4h'].reason, 'Objetivo');
  assert.ok(comparison['4h'].net > comparison['1h'].net);
  series[2] = bar(start + 2 * MINUTE, 100, 100, 106, 98);
  const stopped = compareHorizons([trade], series, start + 240 * MINUTE).paired[0];
  assert.deepEqual(stopped['1h'], stopped['4h']);
  assert.equal(stopped['1h'].ambiguous, true);
});
