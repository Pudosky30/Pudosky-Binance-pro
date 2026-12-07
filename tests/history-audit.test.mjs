import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MINUTE } from '../src/analysis.mjs';
import { historicalDemo, DAY } from '../src/feed.mjs';
import { historicalAudit } from '../src/history-audit.mjs';
import { advance, createLedger, openTrade } from '../src/simulation.mjs';

const END = Date.UTC(2026, 11, 5);
const SYMBOL = 'BTCUSDT';

function historyFixture() {
  const requests = [];
  return {
    requests,
    request: async (path, params) => {
      if (path === '/api/v3/time') return { serverTime: END + 14 * 60 * MINUTE };
      requests.push(params);
      const { startTime, endTime, limit } = params;
      const count = Math.min(limit, (endTime + 1 - startTime) / MINUTE);
      return Array.from({ length: count }, (_, index) => {
        const t = startTime + index * MINUTE;
        const step = (t - END) / MINUTE;
        const price = 120 + ((step + 150_000) % 2880) * .035;
        const burst = step % 100 === -10;
        return [t, price, price + (burst ? 2.1 : .8), price - .8, price + (burst ? 2 : .02),
          burst ? 120 : 40, t + MINUTE - 1];
      });
    },
  };
}

for (const [days, fitDays, validationDays] of [[30, 21, 9], [90, 63, 27]]) {
  test(`evalúa ${days} días con tramos cronológicos independientes y paginación contigua`, async () => {
    const fixture = historyFixture();
    const history = await historicalDemo(SYMBOL, days, { request: fixture.request });
    assert.equal(fixture.requests[0].startTime, END - (days + 5) * DAY);
    assert.equal(fixture.requests.at(-1).endTime, END - 1);
    assert.equal(fixture.requests.length, Math.ceil((days + 5) * 1440 / 1000));
    assert.equal(history.bars.length, (days + 5) * 1440);
    const report = await historicalAudit(SYMBOL, history, days);
    assert.match(report.inputSha256, /^[0-9a-f]{64}$/);
    assert.equal(report.tuned, false);
    const [fit, validation] = report.segments;
    assert.equal(fit.until, validation.from);
    assert.equal(validation.until, END);
    assert.deepEqual(report.segments.map(segment => segment.evaluated), [fitDays * 1440, validationDays * 1440]);
    for (const segment of report.segments) {
      assert.ok(segment.trades.length > 0);
      for (const trade of segment.trades) {
        assert.ok(trade.time >= segment.from && trade.closed < segment.until);
        assert.equal(trade.openTime, trade.time + MINUTE);
      }
      for (const stats of Object.values(segment.stats)) {
        assert.equal(stats.wins + stats.losses + stats.even,
          stats.entries - Number(Boolean(stats.unsettled?.entry)));
        assert.ok(Math.abs(stats.gross - stats.fees - stats.net) < 1e-10);
      }
    }
  });
}

test('rechaza cobertura incompleta, una fecha inválida y un hueco dentro de una página', async () => {
  const cutoff = { endDate: '2026-12-03', request: historyFixture().request };
  const past = await historicalDemo(SYMBOL, 2, cutoff);
  assert.equal(past.end, END - 2 * DAY);
  await assert.rejects(historicalDemo(SYMBOL, 30, { ...cutoff, endDate: '2026-11-31' }), /corte UTC/);
  await assert.rejects(historicalDemo(SYMBOL, 90, {
    request: async path => path.endsWith('/time') ? { serverTime: END } : [],
  }), /no entregó historial continuo/);
  await assert.rejects(historicalDemo(SYMBOL, 30, {
    request: async (path, params) => {
      const rows = await cutoff.request(path, params);
      return Array.isArray(rows) ? rows.filter((_, index) => index !== 20) : rows;
    },
  }), /huecos/);
  await assert.rejects(historicalAudit(SYMBOL, { ...past, bars: past.bars.slice(1) }, 2), /no cubre el periodo/);
});

function priceBar(openTime, open, high, low, close) {
  return { openTime, closeTime: openTime + MINUTE - 1, open, high, low, close, volume: 10 };
}

test('objetivo con salto se ejecuta antes del rango intravela y no añade deslizamiento a la orden límite', () => {
  for (const side of [1, -1]) {
    const ledger = createLedger();
    const time = END;
    openTrade(ledger, SYMBOL, { strategy: 'breakout', time, side, atr: 2 });
    advance(ledger, SYMBOL, priceBar(time + MINUTE, 100, 101, 99, 100));
    const { entry, target } = ledger.open[SYMBOL];
    const open = side === 1 ? 107 : 93;
    advance(ledger, SYMBOL, priceBar(time + 2 * MINUTE, open, 108, 92, 100));
    const trade = ledger.trades[0];
    assert.equal(trade.reason, 'Objetivo con salto de precio');
    assert.equal(trade.exit, target);
    assert.equal(trade.ambiguous, false);
    assert.ok(Math.abs(trade.quantity - 10 / entry) < 1e-12);
    assert.ok(Math.abs(trade.gross - 10 / entry * (target - entry) * side) < 1e-12);
    assert.equal(trade.entryFee, 0.01);
    assert.ok(Math.abs(trade.exitFee - 10 / entry * target * .001) < 1e-12);
    assert.equal(trade.net, trade.gross - trade.fee);
  }
});

test('prioriza el stop si ambos límites se tocan y descarta un objetivo absorbido por costes', () => {
  const ledger = createLedger();
  openTrade(ledger, SYMBOL, { strategy: 'breakout', time: END, side: 1, atr: 2 });
  advance(ledger, SYMBOL, priceBar(END + MINUTE, 100, 108, 92, 100));
  const trade = ledger.trades[0];
  assert.ok(trade.ambiguous);
  assert.equal(trade.reason, 'Stop');
  assert.equal(trade.exit, trade.stop * (1 - .0002));
  openTrade(ledger, SYMBOL, { strategy: 'breakout', time: END + MINUTE, side: 1, atr: .01 });
  advance(ledger, SYMBOL, priceBar(END + 2 * MINUTE, 100, 100.05, 99.95, 100));
  assert.equal(ledger.entryRejected, 1);
  assert.equal(ledger.entries, 1);
  assert.equal(ledger.trades.length, 1);
});
