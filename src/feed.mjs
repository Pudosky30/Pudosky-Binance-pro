import { candle, validateSeries, MINUTE, PERIODS, SYMBOLS, WARMUP } from './analysis.mjs';

const REST = 'https://demo-api.binance.com';
const STREAM = 'wss://demo-stream.binance.com';
export const DEMO_STREAM_PROBE = STREAM + '/ws/btcusdt@kline_1m';
export const MAX_DELAY = 8_000;
const MAX_SILENCE = 15_000;
const HISTORY = 120;
const contextHistory = interval => interval === '1h' ? 4 * HISTORY + 3 : HISTORY;

export async function demoGet(path, params = {}, signal) {
  if (path !== '/api/v3/time' && path !== '/api/v3/klines') throw new Error('Ruta DEMO no habilitada');
  const timeout = AbortSignal.timeout(12_000);
  const url = new URL(path, REST);
  url.search = new URLSearchParams(params);
  const response = await fetch(url, {
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    cache: 'no-store',
    credentials: 'omit',
  });
  if (!response.ok) {
    const detail = response.status === 451 ? ' · Binance DEMO no está disponible desde esta ubicación' : '';
    throw Object.assign(new Error('Binance DEMO HTTP ' + response.status + detail), { status: response.status });
  }
  return response.json();
}

async function syncClock(request, signal) {
  const sent = performance.now();
  const { serverTime } = await request('/api/v3/time', {}, signal);
  const received = performance.now();
  if (!Number.isSafeInteger(serverTime) || serverTime <= 0 || received - sent > MAX_DELAY) {
    throw new Error('Hora DEMO inválida o sincronización demasiado lenta');
  }
  return { now: () => serverTime + performance.now() - (sent + received) / 2, rtt: received - sent };
}

export function parseKline(message, now) {
  const data = message?.data ?? message;
  const k = data?.k;
  if (data?.e !== 'kline' || !k || !SYMBOLS.includes(data.s) ||
      k.s !== data.s || !PERIODS[k.i] || typeof k.x !== 'boolean' ||
      !Number.isSafeInteger(data.E) || data.E < k.t || data.E - now > 2_000 ||
      now - data.E > MAX_DELAY || (k.x && data.E < k.T)) {
    throw new Error('Evento WebSocket inválido o atrasado');
  }
  if (message.stream && message.stream !== data.s.toLowerCase() + '@kline_' + k.i) {
    throw new Error('Canal WebSocket incoherente');
  }
  const bar = candle([k.t, k.o, k.h, k.l, k.c, k.v, k.T], k.i);
  bar.original = { transport: 'websocket', data: message };
  return { symbol: data.s, interval: k.i, eventTime: data.E, final: k.x, bar };
}

export function applyKline(slot, update) {
  const { bar, final, eventTime } = update;
  const last = slot.closed.at(-1);
  if (final && last?.openTime === bar.openTime &&
      ['open', 'high', 'low', 'close', 'volume'].some(field => last[field] !== bar[field])) {
    throw new Error('Cierre DEMO contradictorio');
  }
  if ((last && bar.openTime <= last.openTime) || eventTime < slot.eventTime ||
      (slot.live && bar.openTime < slot.live.openTime) ||
      (slot.live && bar.openTime === slot.live.openTime && bar.volume < slot.live.volume)) return false;
  if (last && bar.openTime !== last.openTime + (bar.closeTime - bar.openTime + 1)) {
    throw new Error('Hueco detectado entre velas DEMO');
  }
  slot.eventTime = eventTime;
  if (final) {
    slot.closed.push(bar);
    if (slot.closed.length > (slot.limit ?? HISTORY)) slot.closed.shift();
    slot.live = null;
  } else {
    slot.live = bar;
  }
  return true;
}

function emptySlots() {
  return Object.fromEntries(SYMBOLS.map(symbol => [
    symbol, Object.fromEntries(Object.keys(PERIODS).map(interval => [
      interval, { closed: [], live: null, eventTime: -1, limit: contextHistory(interval) },
    ])),
  ]));
}

export class DemoFeed {
  constructor({ onChange, onClose, onDiagnostic, request = demoGet, socket = url => new WebSocket(url) }) {
    Object.assign(this, { onChange, onClose, onDiagnostic, request, socket });
    this.slots = emptySlots();
    this.state = 'Desconectado';
    this.started = false;
  }

  start() {
    if (this.started) return;
    this.started = true;
    this.attempt = 0;
    this.connect();
  }

  stop() {
    this.started = false;
    clearTimeout(this.retry);
    this.disconnect();
    this.state = 'Desconectado';
    this.onChange();
  }

  disconnect() {
    const session = this.session;
    this.session = null;
    if (!session) return;
    clearInterval(session.watchdog);
    session.controller.abort();
    session.ws?.close();
  }

  reconnect() {
    if (!this.session?.ready) return false;
    this.session.ws.close(1000);
    return true;
  }

  failed(session, reason, status) {
    if (this.session !== session) return;
    this.disconnect();
    if (!this.started) return;
    if (status === 451) {
      this.started = false;
      this.state = reason;
      this.onDiagnostic?.('blocked', { reason });
      this.onChange();
      return;
    }
    const delay = Math.min(30_000, 1_000 * 2 ** this.attempt++) + Math.round(Math.random() * 500);
    this.state = reason + ' · reintento en ' + Math.ceil(delay / 1000) + ' s';
    this.onDiagnostic?.('retry', { reason, delay });
    this.onChange();
    this.retry = setTimeout(() => this.connect(), delay);
  }

  async connect() {
    const session = { controller: new AbortController(), queue: [], ready: false };
    this.session = session;
    this.slots = emptySlots();
    this.state = 'Sincronizando con Binance Spot DEMO…';
    this.onChange();
    try {
      const signal = session.controller.signal;
      session.clock = await syncClock(this.request, signal);
      if (this.session !== session) return;
      this.onDiagnostic?.('clock', { rtt: Math.round(session.clock.rtt) });
      const streams = SYMBOLS.flatMap(symbol => Object.keys(PERIODS).map(interval =>
        symbol.toLowerCase() + '@kline_' + interval));
      const ws = session.ws = this.socket(STREAM + '/stream?streams=' + streams.join('/'));
      ws.addEventListener('message', event => this.receive(session, event.data));
      ws.addEventListener('close', () => this.failed(session, 'WebSocket DEMO cerrado'));
      ws.addEventListener('error', () => this.failed(session, 'Error de WebSocket DEMO'));
      await new Promise((resolve, reject) => {
        ws.addEventListener('open', resolve, { once: true });
        AbortSignal.any([signal, AbortSignal.timeout(12_000)]).addEventListener('abort',
          () => reject(new Error('El WebSocket DEMO no abrió a tiempo')), { once: true });
      });
      if (this.session !== session) return;
      this.onDiagnostic?.('socket');
      const cutoff = session.clock.now();
      const pairs = SYMBOLS.flatMap(symbol => Object.keys(PERIODS).map(interval => [symbol, interval]));
      // Limit fetch concurrency and retain arriving socket updates until the baseline is complete.
      for (let index = 0; index < pairs.length; index += 4) {
        await Promise.all(pairs.slice(index, index + 4).map(async ([symbol, interval]) => {
          const limit = contextHistory(interval);
          const rows = await this.request('/api/v3/klines', { symbol, interval, limit: limit + 1 }, signal);
          const closed = rows.map(row => ({ ...candle(row, interval), original: { transport: 'rest', data: row } }))
            .filter(bar => bar.closeTime < cutoff).slice(-limit);
          validateSeries(closed, interval);
          if (closed.length < WARMUP || cutoff - closed.at(-1).closeTime > PERIODS[interval] + MAX_DELAY) {
            throw new Error('Historial DEMO incompleto o atrasado');
          }
          if (this.session === session) this.slots[symbol][interval].closed = closed;
        }));
        if (this.session !== session) return;
      }
      for (const update of session.queue) applyKline(this.slots[update.symbol][update.interval], update);
      session.queue = [];
      session.ready = true;
      session.readyAt = performance.now();
      session.syncedAt = session.readyAt;
      this.state = 'WebSocket DEMO conectado · verificando datos';
      session.watchdog = setInterval(() => this.check(session), 1000);
      this.onChange();
    } catch (error) {
      this.failed(session, error.message || 'Error al sincronizar DEMO', error.status);
    }
  }

  async check(session) {
    if (this.session !== session) return;
    if (SYMBOLS.every(symbol => this.healthy(symbol))) {
      this.attempt = 0;
      this.state = 'WebSocket DEMO · datos verificados';
    } else {
      this.state = 'Datos incompletos o atrasados · operaciones bloqueadas';
      if (performance.now() - session.readyAt > MAX_SILENCE) {
        this.failed(session, this.state);
        return;
      }
    }
    this.onChange();
    if (performance.now() - session.syncedAt >= 300_000) {
      session.syncedAt = performance.now();
      try {
        session.clock = await syncClock(this.request, session.controller.signal);
      } catch (error) {
        this.failed(session, error.message, error.status);
      }
    }
  }

  receive(session, raw) {
    if (this.session !== session) return;
    let update;
    try {
      update = parseKline(JSON.parse(raw), session.clock.now());
    } catch {
      this.onDiagnostic?.('rejected');
      return;
    }
    if (!session.ready) {
      if (session.queue.length < 2048) session.queue.push(update);
      else this.failed(session, 'Cola WebSocket DEMO excedida');
      return;
    }
    try {
      if (!applyKline(this.slots[update.symbol][update.interval], update)) return;
    } catch (error) {
      this.onDiagnostic?.('conflict');
      this.failed(session, error.message);
      return;
    }
    this.onDiagnostic?.('update', {
      symbol: update.symbol, interval: update.interval,
      delay: Math.max(0, Math.round(session.clock.now() - update.eventTime)),
    });
    if (update.final) this.onClose(update);
    this.onChange();
  }

  healthy(symbol) {
    const session = this.session;
    if (!session?.ready) return false;
    const now = session.clock.now();
    return Object.entries(this.slots[symbol]).every(([interval, slot]) =>
      now - slot.eventTime <= MAX_DELAY && now - slot.eventTime >= -2000 &&
      now - slot.closed.at(-1)?.closeTime <= PERIODS[interval] + MAX_DELAY);
  }

  latency(symbol) {
    const slot = this.slots[symbol]['1m'];
    if (!this.session?.ready || slot.eventTime < 0) return null;
    const { clock } = this.session;
    return { delay: Math.max(0, Math.round(clock.now() - slot.eventTime)), rtt: Math.round(clock.rtt) };
  }

  entryQuote(symbol) {
    const session = this.session;
    if (!session?.ready || !this.healthy(symbol)) return null;
    const { live, eventTime } = this.slots[symbol]['1m'];
    const now = session.clock.now();
    if (!live || live.openTime > now || now > live.closeTime || eventTime < live.openTime ||
        now - eventTime > MAX_DELAY || eventTime - now > 2_000) return null;
    return { price: live.close, openTime: live.openTime, eventTime, checkedAt: now, original: live.original };
  }
}

export const HISTORY_DAYS = Object.freeze([2, 3, 7, 30, 90]);
export const DAY = 1440 * MINUTE;

export class HistoryCoverageError extends Error {
  constructor(missingAt) {
    super('Binance DEMO no entregó historial continuo para todo el periodo solicitado (huecos de cobertura)');
    this.missingAt = missingAt;
  }
}

export async function historicalDemo(symbol, days, {
  endDate, onProgress, signal, request = demoGet, warmupDays = days >= 30 ? 5 : 0, earliestEvaluation, retainOriginal = false,
} = {}) {
  if (!SYMBOLS.includes(symbol) || !HISTORY_DAYS.includes(days)) {
    throw new Error('Selecciona un periodo DEMO de 2, 3, 7, 30 o 90 días');
  }
  const clock = await syncClock(request, signal);
  const dayEnd = Math.floor(clock.now() / DAY) * DAY;
  const end = endDate ? Date.parse(endDate + 'T00:00:00Z')
    : days >= 30 ? dayEnd : Math.floor(clock.now() / MINUTE) * MINUTE;
  if (endDate && (!/^\d{4}-\d{2}-\d{2}$/.test(endDate) || !Number.isFinite(end) ||
      new Date(end).toISOString().slice(0, 10) !== endDate || end > dayEnd)) {
    throw new Error('Selecciona una fecha de corte UTC válida, hasta el día actual');
  }
  const evaluatedFrom = end - days * DAY;
  if (earliestEvaluation !== undefined && evaluatedFrom < earliestEvaluation) {
    throw new Error('El historial nuevo no alcanza para ese horizonte después del corte anterior. Elige un corte posterior cuando existan suficientes velas DEMO.');
  }
  const start = evaluatedFrom - warmupDays * DAY;
  if (start < 0) throw new Error('Fecha de corte demasiado antigua para este periodo');
  const bars = [];
  const originalRows = retainOriginal ? [] : null;
  let cursor = start;
  while (cursor < end) {
    const rows = await request('/api/v3/klines', {
      symbol, interval: '1m', startTime: cursor, endTime: end - 1, limit: 1000,
    }, signal);
    const page = rows.map(row => candle(row, '1m'));
    if (!page.length || page[0].openTime > cursor) throw new HistoryCoverageError(cursor);
    if (page.length > 1000 || page[0].openTime < cursor || page.at(-1).closeTime >= end) {
      throw new Error('Binance DEMO devolvió velas fuera del rango solicitado');
    }
    for (let index = 1; index < page.length; index++) {
      const expected = page[index - 1].openTime + MINUTE;
      if (page[index].openTime > expected) throw new HistoryCoverageError(expected);
      if (page[index].openTime < expected) throw new Error('Historial con duplicados o velas fuera de orden');
    }
    bars.push(...page);
    originalRows?.push(...rows);
    cursor = page.at(-1).closeTime + 1;
    onProgress?.(bars.length, (end - start) / MINUTE);
  }
  return { bars, evaluatedFrom, end, ...(originalRows ? { originalRows } : {}) };
}
