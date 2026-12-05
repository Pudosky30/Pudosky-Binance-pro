import assert from 'node:assert/strict';
import { test } from 'node:test';
import { aggregate, analyze, candle, classifySignals, indicators, MINUTE, PERIODS, STRATEGIES, SYMBOLS, validateSeries } from '../src/analysis.mjs';
import { applyKline, DemoFeed, demoGet, parseKline } from '../src/feed.mjs';
import { advance, backtest, createLedger, openTrade, summarize, STAKE } from '../src/simulation.mjs';

const HOUR = PERIODS['1h'];
const origin = 1_800_000_000_000;
const fixtureTime = origin + 10_000;
const row = (start, period = MINUTE, price = 100) => [
  start, String(price), String(price + 1), String(price - 1), String(price + .5), '40', start + period - 1,
];
const bar = (start, overrides = {}) => ({ ...candle(row(start), '1m'), ...overrides });
const signal = (time, side = 1) => ({ time, side, strategy: 'breakout', atr: 1, large: false });

function message(symbol, interval, time = fixtureTime) {
  const period = PERIODS[interval];
  const start = Math.floor(time / period) * period;
  const [t, o, h, l, c, v, T] = row(start, period);
  return { stream: symbol.toLowerCase() + '@kline_' + interval, data: {
    e: 'kline', E: time, s: symbol, k: { s: symbol, i: interval, t, T, o, h, l, c, v, x: false },
  } };
}

test('valida OHLCV, límites de tiempo, campos vacíos, huecos y duplicados', () => {
  assert.equal(candle(row(origin), '1m').close, 100.5);
  for (const [index, invalid] of [[0, origin + 1], [2, '90'], [3, '0'], [5, ''], [5, '-1'], [6, origin]]) {
    const raw = row(origin);
    raw[index] = invalid;
    assert.throws(() => candle(raw, '1m'), /inválid/i);
  }
  assert.throws(() => validateSeries([bar(origin), bar(origin + 2 * MINUTE)], '1m'), /huecos/);
  assert.throws(() => validateSeries([bar(origin), bar(origin)], '1m'), /duplicados/);
});

test('calcula EMA, RSI, MACD, ATR, soportes y volumen con velas cerradas', () => {
  const rising = Array.from({ length: 60 }, (_, i) => candle(row(origin + i * MINUTE, MINUTE, 100 + i), '1m'));
  const i = indicators(rising);
  assert.equal(i.rsi, 100);
  assert.equal(i.trend, 1);
  assert.equal(i.relativeVolume, 1);
  assert.ok(i.macd > 0 && i.atr >= 2 && i.fast > i.slow);
  assert.equal(i.support, 138);
  assert.equal(i.resistance, 159);
  const result = analyze(Object.fromEntries(Object.keys(PERIODS).map(interval => [
    interval, [...rising.slice(0, -1), bar(rising.at(-1).openTime, { open: 158, close: 161, high: 162, low: 157, volume: 60 })],
  ])));
  assert.ok(result.signals.some(s => s.strategy === 'breakout' && s.side === 1 && !s.large));
});

function decisionFixture(strategy, side = 1) {
  const profiles = {
    breakout: { last: { open: 104, close: 105, low: 103, high: 106 }, support: 96, resistance: 104 },
    pullback: { last: { open: 102, close: 103, low: 101.8, high: 104 }, support: 96, resistance: 104 },
    reversal: { last: { open: 99.5, close: 101, low: 98, high: 102 }, support: 99, resistance: 104 },
  };
  const { last, support, resistance } = profiles[strategy];
  const reflect = price => 100 + (price - 100) * side;
  const frame = {
    last: { open: reflect(last.open), close: reflect(last.close),
      low: reflect(side === 1 ? last.low : last.high), high: reflect(side === 1 ? last.high : last.low), openTime: origin },
    previous: { close: reflect(103) }, fast: reflect(103), slow: reflect(102), priorFast: reflect(102),
    priorAtr: 1, histogram: side, rsi: side === 1 ? 62 : 38, relativeVolume: 1.4,
    support: reflect(side === 1 ? support : resistance), resistance: reflect(side === 1 ? resistance : support),
  };
  const higher = { atr: 1, fast: reflect(103), slow: reflect(102), trend: side, support: 85, resistance: 115 };
  return { '1m': frame, '5m': { ...higher }, '15m': { ...higher }, '1h': { ...higher } };
}

test('confirma ruptura, retroceso y falsa ruptura en ambas direcciones', () => {
  for (const strategy of Object.keys(STRATEGIES)) {
    for (const side of [1, -1]) {
      const frames = decisionFixture(strategy, side);
      assert.ok(classifySignals(frames).signals.some(s => s.strategy === strategy && s.side === side && s.large));
      frames['1h'].fast = frames['1h'].slow;
      assert.ok(classifySignals(frames).signals.some(s => s.strategy === strategy && s.side === side && !s.large));
    }
  }
});

test('registra causas de rechazo por tendencia, volumen, nivel y costes', () => {
  const frames = decisionFixture('breakout');
  frames['1m'].relativeVolume = 1;
  frames['1h'].fast = 100;
  frames['1h'].trend = -1;
  frames['15m'].resistance = 106;
  const result = classifySignals(frames);
  assert.equal(result.signals.length, 0);
  assert.deepEqual(result.rejected.find(s => s.strategy === 'breakout').reasons,
    ['tendencia', 'volumen', 'nivel superior']);
  const tight = decisionFixture('breakout');
  tight['1m'].priorAtr = .001;
  assert.deepEqual(classifySignals(tight).rejected.find(s => s.strategy === 'breakout').reasons, ['costes']);
  const sweep = decisionFixture('reversal');
  sweep['1m'].last.low = 98.95;
  assert.ok(classifySignals(sweep).rejected.some(s => s.strategy === 'reversal' && s.reasons.includes('recuperación')));
  const pullback = decisionFixture('pullback');
  pullback['1m'].previous.close = 101;
  assert.ok(classifySignals(pullback).rejected.some(s => s.strategy === 'pullback' && s.reasons.includes('estructura')));
});

test('agrega únicamente intervalos completos y históricos contiguos', () => {
  const minutes = Array.from({ length: 9 }, (_, i) => bar(origin + (i + 1) * MINUTE));
  const blocks = aggregate(minutes, '5m');
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].openTime, origin + 5 * MINUTE);
  assert.equal(blocks[0].volume, 200);
  assert.equal(blocks[0].closeTime, origin + 10 * MINUTE - 1);
});

test('verifica eventos DEMO y descarta datos atrasados, incoherentes y duplicados', () => {
  const input = message('BTCUSDT', '1m');
  const update = parseKline(input, fixtureTime);
  assert.equal(update.bar.close, 100.5);
  assert.throws(() => parseKline(input, fixtureTime + 8001), /atrasado/);
  assert.throws(() => parseKline(input, fixtureTime - 2001), /inválido/);
  assert.throws(() => parseKline({ ...input, stream: 'ethusdt@kline_1m' }, fixtureTime), /incoherente/);
  assert.throws(() => parseKline({ ...input, data: { ...input.data, k: { ...input.data.k, x: true } } }, fixtureTime), /inválido/);
  const slot = { closed: [bar(origin - MINUTE)], live: null, eventTime: -1 };
  assert.ok(applyKline(slot, update));
  assert.equal(applyKline(slot, { ...update, eventTime: update.eventTime - 1 }), false);
  assert.equal(applyKline(slot, { ...update, bar: { ...update.bar, volume: 30 } }), false);
  assert.ok(applyKline(slot, { ...update, final: true, eventTime: origin + MINUTE }));
  assert.equal(applyKline(slot, { ...update, final: true, eventTime: origin + MINUTE }), false);
  assert.throws(() => applyKline(slot, { ...update, final: true, bar: { ...update.bar, close: 99 } }), /contradictorio/);
  assert.throws(() => applyKline(slot, { ...update, eventTime: origin + 2 * MINUTE, bar: bar(origin + 2 * MINUTE) }), /Hueco/);
});

test('limita REST a datos públicos DEMO', async () => {
  for (const path of ['/api/v3/order', 'https://api.binance.com/api/v3/time']) {
    await assert.rejects(demoGet(path), /no habilitada/);
  }
});

test('el simulador entra en la vela siguiente, cobra dos comisiones y bloquea duplicados', () => {
  const ledger = createLedger();
  const id = 'BTCUSDT';
  assert.equal(STAKE, 10);
  assert.ok(openTrade(ledger, id, signal(origin)));
  assert.equal(openTrade(ledger, id, signal(origin)), false);
  advance(ledger, id, bar(origin));
  assert.equal(ledger.open[id].entry, null);
  advance(ledger, id, bar(origin + MINUTE, { high: 104, low: 97 }));
  assert.equal(ledger.trades.length, 1);
  const t = ledger.trades[0];
  assert.equal(t.reason, 'Stop');
  assert.equal(t.entry, 100.02);
  assert.ok(Math.abs(t.fee - STAKE * .001 * (1 + t.exit / t.entry)) < 1e-12);
  assert.equal(t.net, t.gross - t.fee);
  assert.equal(openTrade(ledger, id, signal(origin)), false);
  assert.equal(summarize(ledger.trades).losses, 1);
});

test('pausa tras tres pérdidas y no sintetiza un precio si hay un hueco', () => {
  const ledger = createLedger();
  for (let i = 0; i < 3; i++) {
    assert.ok(openTrade(ledger, 'BTCUSDT', signal(origin + 2 * i * MINUTE, -1)));
    advance(ledger, 'BTCUSDT', bar(origin + (i * 2 + 1) * MINUTE, { high: 103 }));
  }
  assert.equal(ledger.halt, 'Tres pérdidas consecutivas');
  assert.equal(openTrade(ledger, 'ETHUSDT', signal(origin + 6 * MINUTE)), false);
  const gap = createLedger();
  openTrade(gap, 'BTCUSDT', signal(origin));
  advance(gap, 'BTCUSDT', bar(origin + 2 * MINUTE));
  assert.match(gap.halt, /Discontinuidad/);
  assert.deepEqual(gap.trades, []);
  assert.equal(gap.open.BTCUSDT.entry, null);
});

test('backtest independiente, cierre temporal y sin acceso a velas futuras', () => {
  const bars = Array.from({ length: 4200 }, (_, index) => {
    const time = origin + index * MINUTE;
    const price = 120 + index * .035;
    const burst = index % 100 === 10;
    return bar(time, { open: price, close: price + (burst ? 1.2 : .05),
      low: price - .5, high: price + (burst ? 1.3 : .5), volume: burst ? 90 : 40 });
  });
  const prefix = bars.slice(0, 3100);
  const first = backtest('BTCUSDT', prefix);
  const entire = backtest('BTCUSDT', bars);
  assert.ok(first.evaluated > 0);
  assert.ok(entire.evaluated > first.evaluated);
  assert.deepEqual(Object.keys(entire.ledgers), Object.keys(STRATEGIES));
  assert.ok(first.ledgers.breakout.trades.length > 0);
  assert.notEqual(entire.ledgers.pullback.trades, entire.ledgers.breakout.trades);
  for (const id of Object.keys(STRATEGIES)) {
    assert.deepEqual(first.ledgers[id].trades,
      entire.ledgers[id].trades.filter(t => t.closed <= prefix.at(-1).closeTime));
  }
  assert.throws(() => backtest('BTCUSDT', bars.slice(0, 100)), /Historial insuficiente/);
  const ledger = createLedger();
  openTrade(ledger, 'BTCUSDT', signal(origin));
  for (let i = 1; i <= 20; i++) advance(ledger, 'BTCUSDT', bar(origin + MINUTE * i));
  assert.equal(ledger.trades[0].reason, 'Tiempo máximo');
});

async function waitFor(condition) {
  const deadline = performance.now() + 4000;
  while (!condition() && performance.now() < deadline) await new Promise(resolve => setTimeout(resolve, 15));
  assert.ok(condition(), 'El flujo DEMO simulado no alcanzó el estado esperado');
}

test('flujo REST/WebSocket, 16 canales, recuperación y parada', async t => {
  const sockets = [];
  const updates = [];
  class Socket extends EventTarget {
    close() {
      this.closed = true;
      this.dispatchEvent(new Event('close'));
    }
    updates() {
      for (const symbol of SYMBOLS) for (const interval of Object.keys(PERIODS)) {
        this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(message(symbol, interval)) }));
      }
    }
  }
  const feed = new DemoFeed({
    onChange() {},
    onClose: update => updates.push(update),
    socket(url) {
      assert.match(url, /^wss:\/\/demo-stream\.binance\.com\/stream\?streams=/);
      assert.equal(url.split('@kline_').length - 1, 16);
      const ws = new Socket();
      sockets.push(ws);
      setImmediate(() => {
        ws.dispatchEvent(new Event('open'));
        ws.updates();
      });
      return ws;
    },
    async request(path, params) {
      if (path === '/api/v3/time') return { serverTime: fixtureTime };
      const p = PERIODS[params.interval];
      return Array.from({ length: 121 }, (_, i) => row(origin - (120 - i) * p, p));
    },
  });
  t.after(() => feed.stop());
  feed.start();
  await waitFor(() => SYMBOLS.every(symbol => feed.healthy(symbol)));
  assert.equal(feed.slots.BTCUSDT['1m'].closed.length, 120);
  assert.equal(feed.slots.BTCUSDT['1m'].live.close, 100.5);
  assert.equal(updates.length, 0);
  assert.ok(feed.latency('BTCUSDT').delay >= 0);
  sockets[0].close();
  assert.equal(feed.healthy('BTCUSDT'), false);
  await waitFor(() => sockets.length === 2 && feed.healthy('BTCUSDT'));
  feed.stop();
  sockets[1].updates();
  assert.equal(feed.started, false);
  assert.equal(feed.healthy('BTCUSDT'), false);
  assert.equal(updates.length, 0);
});

test('detiene el flujo al detectar HTTP 451 sin abrir WebSocket ni reintentar', async t => {
  let requests = 0;
  const events = [];
  const feed = new DemoFeed({
    onChange() {},
    onClose() {},
    onDiagnostic: type => events.push(type),
    async request() {
      requests++;
      throw Object.assign(new Error('Binance DEMO HTTP 451'), { status: 451 });
    },
    socket() {
      assert.fail('WebSocket no debe abrirse después de HTTP 451');
    },
  });
  t.after(() => feed.stop());
  feed.start();
  await waitFor(() => !feed.started);
  assert.equal(feed.session, null);
  assert.equal(feed.state, 'Binance DEMO HTTP 451');
  assert.deepEqual(events, ['blocked']);
  assert.equal(requests, 1);
  assert.equal(feed.retry, undefined);
});
