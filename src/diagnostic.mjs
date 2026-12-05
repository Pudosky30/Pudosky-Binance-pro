import { PERIODS, SYMBOLS } from './analysis.mjs';
import { DemoFeed, DEMO_STREAM_PROBE } from './feed.mjs';
import { EMERGENCY_KEY } from './simulation.mjs';

const TOTAL_CHANNELS = SYMBOLS.length * Object.keys(PERIODS).length;
const CHECKS = {
  launcher: 'Servidor local',
  native: 'REST desde Windows o el sistema local',
  rest: 'REST desde el navegador',
  socket: 'WebSocket DEMO',
  sync: 'Sincronización REST–WebSocket',
  quality: 'Calidad y continuidad',
  latency: 'Latencia',
  retry: 'Reconexión',
};
const STATES = {
  pending: 'Pendiente', passed: 'Correcto', failed: 'Falló', blocked: 'Bloqueado',
  skipped: 'Sin comprobar', cancelled: 'Cancelado',
};
const ACCESS_451 = 'HTTP 451 al consultar Binance DEMO. Consulta la disponibilidad oficial desde tu ubicación.';
const REST_ACTIONS = {
  tls: 'Revisa la fecha y hora de Windows, las actualizaciones de certificados y la configuración de red con el administrador.',
  dns: 'Revisa la resolución DNS de demo-api.binance.com desde la conexión habitual.',
  timeout: 'Revisa la conectividad y las reglas del firewall para HTTPS saliente.',
  connection: 'Revisa la conectividad, TLS y las reglas de red de tu organización.',
  invalid_payload: 'Comprueba si un filtro de red está devolviendo una respuesta distinta de la API DEMO.',
  http: 'Consulta el estado y los límites de la API DEMO antes de volver a probar.',
};

function waitFor(test, ms, signal) {
  return new Promise((resolve, reject) => {
    const deadline = performance.now() + ms;
    const timer = setInterval(check, 100);
    signal.addEventListener('abort', check, { once: true });
    check();
    function check() {
      const ready = !signal.aborted && test();
      if (!ready && !signal.aborted && performance.now() < deadline) return;
      clearInterval(timer);
      signal.removeEventListener('abort', check);
      if (signal.aborted) reject(signal.reason);
      else resolve(ready);
    }
  });
}

async function local(path, signal) {
  const response = await fetch(path, { cache: 'no-store', credentials: 'omit',
    signal: AbortSignal.any([signal, AbortSignal.timeout(9_000)]) });
  if (!response.ok || !response.headers.get('Content-Type')?.includes('application/json')) return null;
  return response.json();
}

async function socketWithoutRest(signal) {
  const socket = new WebSocket(DEMO_STREAM_PROBE);
  let result;
  socket.addEventListener('message', () => { result = 'message'; });
  socket.addEventListener('error', () => { result ??= 'error'; });
  socket.addEventListener('close', () => { result ??= 'error'; });
  try {
    await waitFor(() => result !== undefined, 10_000, signal);
    return result === 'message';
  } finally {
    socket.close();
  }
}

function latencyStats(samples) {
  const ordered = [...samples].sort((a, b) => a - b);
  const percentile = fraction => ordered[Math.ceil(ordered.length * fraction) - 1];
  return { events: ordered.length, p50Ms: percentile(.50), p95Ms: percentile(.95), maxMs: ordered.at(-1) };
}

export async function runDiagnostic({ signal, publish, connectMs = 24_000, qualityMs = 70_000 }) {
  const report = {
    version: '9.3.5', schema: 1, startedUtc: new Date().toISOString(),
    environment: 'Binance Spot DEMO', execution: 'disabled', system: null,
    browser: navigator.userAgent, markets: SYMBOLS, intervals: Object.keys(PERIODS),
    checks: Object.fromEntries(Object.keys(CHECKS).map(key => [key, { state: 'pending' }])),
  };
  let feed;
  function set(key, state, detail, metrics) {
    report.checks[key] = { state, detail, ...(metrics ? { metrics } : {}) };
    publish(report);
  }
  publish(report);
  try {
    if (!window.isSecureContext || !window.WebSocket || !AbortSignal.any || !AbortSignal.timeout) {
      set('launcher', 'blocked', 'Abre el iniciador local con Edge, Chrome o Firefox actualizado.');
      return report;
    }
    if (localStorage.getItem(EMERGENCY_KEY) === '1') {
      set('launcher', 'blocked', 'Parada de emergencia activa. Restablece el monitor para poder diagnosticar de nuevo.');
      return report;
    }

    const info = await local('/local/health', signal).catch(() => null);
    signal.throwIfAborted();
    if (info?.app === 'pudosky-v93-local') {
      report.system = info.system;
      set('launcher', 'passed', 'Servidor local accesible.');
      const native = await local('/local/rest-probe', signal).catch(() => null);
      signal.throwIfAborted();
      if (native?.status === 451) {
        set('native', 'blocked', ACCESS_451, native);
        set('rest', 'skipped', 'Pruebas de red detenidas tras el HTTP 451.');
        return report;
      }
      if (native) {
        set('native', native.reason === 'ok' ? 'passed' : 'failed', native.reason === 'ok'
          ? 'HTTP 200 y hora pública válida.'
          : (native.status ? 'HTTP ' + native.status + '. ' : '') + (REST_ACTIONS[native.reason] ?? REST_ACTIONS.connection),
        native);
      } else {
        set('native', 'failed', 'El sondeo local no respondió. Cierra el iniciador y ábrelo de nuevo.');
      }
    } else {
      set('launcher', 'skipped', 'Servidor estático detectado. Usa Diagnosticar-Pudosky.cmd para incluir el sondeo del sistema.');
      set('native', 'skipped', 'La página solo puede comprobar la conexión del navegador.');
    }

    let opened = 0;
    let clock;
    let blocked = false;
    let rejected = 0;
    let conflicts = 0;
    let retries = 0;
    let lastFailure = '';
    const events = [];
    const observed = new Set();
    const closed = new Set();
    let sampling = false;
    feed = new DemoFeed({
      onChange() {},
      onClose(update) {
        if (sampling && update.interval === '1m') closed.add(update.symbol);
      },
      onDiagnostic(type, detail) {
        if (type === 'clock') clock = detail;
        if (type === 'socket') opened++;
        if (type === 'blocked') blocked = true;
        if (type === 'retry') {
          retries++;
          lastFailure = detail.reason;
        }
        if (type === 'rejected') rejected++;
        if (type === 'conflict') conflicts++;
        if (type === 'update' && sampling) {
          observed.add(detail.symbol + ':' + detail.interval);
          events.push(detail.delay);
        }
      },
    });
    feed.start();
    const healthy = () => SYMBOLS.every(symbol => feed.healthy(symbol));
    await waitFor(() => blocked || healthy(), connectMs, signal);
    set('rest', blocked ? 'blocked' : clock ? 'passed' : 'failed', blocked ? ACCESS_451
      : clock ? 'Hora pública válida y reloj sincronizado.' : 'No se obtuvo una hora válida. Consulta el sondeo local y revisa el acceso HTTPS del navegador.', clock);
    if (blocked) return report;
    if (!opened && !clock) {
      feed.stop();
      // Browser WebSockets do not expose the HTTP status of a failed upgrade.
      const received = await socketWithoutRest(signal);
      set('socket', received ? 'passed' : 'failed', received ? 'Canal BTC/USDT abierto con mensajes. La sincronización requiere REST.'
        : 'No se recibieron mensajes. Revisa si el firewall o proxy corporativo permite WebSocket seguro en el puerto 443.');
      return report;
    }
    set('socket', opened ? 'passed' : 'failed', opened ? 'Se abrió el flujo WebSocket combinado.'
      : 'El navegador no pudo abrir el WebSocket. Revisa el acceso a demo-stream.binance.com por el puerto 443.', { opened });
    const channels = Object.fromEntries(SYMBOLS.map(symbol =>
      [symbol, Object.fromEntries(Object.entries(feed.slots[symbol]).map(([interval, slot]) => [interval, slot.closed.length]))]));
    const synchronized = healthy();
    set('sync', synchronized ? 'passed' : opened ? 'failed' : 'skipped',
      synchronized ? 'Los 16 canales tienen historial continuo y eventos recientes.'
        : 'No se completó el historial o faltan eventos recientes en algún intervalo.', { channels, retries, lastFailure });
    if (!synchronized) return report;

    sampling = true;
    const baselineRetries = retries;
    const baselineRejected = rejected;
    const baselineConflicts = conflicts;
    await waitFor(() => blocked || (observed.size === TOTAL_CHANNELS && closed.size === SYMBOLS.length) ||
      retries > baselineRetries, qualityMs, signal);
    sampling = false;
    const invalid = rejected - baselineRejected;
    const inconsistent = conflicts - baselineConflicts;
    const quality = !blocked && healthy() && observed.size === TOTAL_CHANNELS &&
      closed.size === SYMBOLS.length && !invalid && !inconsistent && retries === baselineRetries;
    set('quality', quality ? 'passed' : 'failed', quality
      ? 'Los 16 canales enviaron datos válidos y se verificó un cierre de 1m por mercado.'
      : 'La muestra quedó incompleta o presentó eventos inválidos, atrasados o discontinuos.',
    { channels: observed.size, minuteCloses: [...closed], invalid, inconsistent, retries: retries - baselineRetries });
    set('latency', events.length ? 'passed' : 'skipped', events.length
      ? 'Edad estimada al recibir eventos aceptados. El resumen no incluye eventos descartados.'
      : 'Sin eventos válidos suficientes para medir latencia.',
    events.length ? { restRttMs: clock.rtt, ...latencyStats(events) } : undefined);
    if (blocked) {
      set('rest', 'blocked', ACCESS_451);
      return report;
    }
    const previous = opened;
    const start = performance.now();
    if (!feed.reconnect()) {
      set('retry', 'skipped', 'La conexión no estaba sincronizada para provocar un cierre controlado.');
      return report;
    }
    await waitFor(() => blocked || (opened > previous && healthy()), connectMs, signal);
    const recovered = !blocked && opened > previous && healthy();
    if (blocked) set('rest', 'blocked', ACCESS_451);
    set('retry', recovered ? 'passed' : 'failed', recovered
      ? 'Tras el cierre controlado se abrió otro WebSocket y se verificaron los 16 canales.'
      : 'No se recuperó la sincronización en el plazo de prueba. Revisa la red y repite el diagnóstico.',
    { elapsedMs: Math.round(performance.now() - start), opened: opened - previous, lastFailure });
  } catch (error) {
    report.interrupted = signal.aborted ? String(signal.reason?.message ?? 'Cancelado') :
      'El navegador interrumpió el diagnóstico. Revisa el almacenamiento local y actualiza el navegador.';
  } finally {
    feed?.stop();
    report.finishedUtc = new Date().toISOString();
    for (const check of Object.values(report.checks)) {
      if (check.state === 'pending') {
        check.state = signal.aborted ? 'cancelled' : 'skipped';
        check.detail = 'Comprobación sin completar.';
      }
    }
    publish(report);
  }
  return report;
}

const get = id => document.getElementById(id);
let controller;
let result;

function render(report) {
  result = report;
  const rows = Object.entries(report.checks).map(([key, item]) => {
    const row = document.createElement('tr');
    for (const value of [CHECKS[key], STATES[item.state], item.detail ?? '—']) {
      row.insertCell().textContent = value;
    }
    row.cells[1].className = item.state === 'passed' ? 'up' : item.state === 'failed' || item.state === 'blocked' ? 'down' : '';
    return row;
  });
  get('checks').replaceChildren(...rows);
  get('download').disabled = !report.finishedUtc;
  if (report.finishedUtc) get('progress').textContent = report.interrupted ?? 'Diagnóstico terminado. Revisa cada comprobación y descarga el informe.';
}

async function start() {
  if (controller) return;
  controller = new AbortController();
  get('run').disabled = true;
  get('cancel').disabled = false;
  get('progress').textContent = 'Comprobando Binance DEMO. Mantén esta pestaña visible. La prueba puede tardar unos dos minutos.';
  try {
    await runDiagnostic({ signal: controller.signal, publish: render });
  } finally {
    controller = null;
    get('run').disabled = false;
    get('cancel').disabled = true;
  }
}

get('run').disabled = false;
get('progress').textContent = 'Ejecuta las comprobaciones desde la conexión habitual de este equipo.';
get('run').onclick = start;
get('cancel').onclick = () => controller?.abort(new Error('Diagnóstico cancelado.'));
get('download').onclick = () => {
  if (!result?.finishedUtc) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'pudosky-diagnostico-' + result.startedUtc.replace(/[:.]/g, '-') + '.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
window.addEventListener('storage', event => {
  if (event.key === EMERGENCY_KEY && event.newValue === '1') controller?.abort(new Error('Parada de emergencia activada.'));
});
window.addEventListener('pagehide', () => controller?.abort());
if (new URLSearchParams(location.search).get('auto') === '1') void start();
