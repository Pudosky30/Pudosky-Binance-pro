"""Panel local y supervisor del motor Freqtrade Spot DEMO."""
from contextlib import closing
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError

import transporte
from diagnostico_piloto import resumen

FRESH_SECONDS = 20


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def write_snapshot(state, data):
    temporary = state/'panel.tmp'
    temporary.write_text(json.dumps(data,allow_nan=False,ensure_ascii=False),encoding='utf-8')
    try:
        temporary.replace(state/'panel.json')
    except PermissionError:  # Windows puede mantener el archivo abierto durante una lectura.
        temporary.unlink(missing_ok=True)


class Monitor:
    def __init__(self, state):
        self.state = state
        self.checked = float('-inf')
        self.exchange = {}
        self.last = float('-inf')

    def update(self, now, wallet, orders, book, *, activity=None):
        tick = time.monotonic()
        if tick-self.last < 4.5:
            return
        self.last = tick
        if tick-self.checked >= 30:
            self.checked = tick
            start = time.monotonic()
            try:
                response = transporte.get_json(transporte.ORIGIN+'/api/v3/time')
                if not isinstance(response.get('serverTime'),int):
                    raise ValueError('reloj inválido')
                self.exchange = dict(ok=True,http=200,marca=now.isoformat(),
                                     latencia_ms=round((time.monotonic()-start)*1000))
            except HTTPError as err:
                self.exchange = dict(ok=False,http=err.code,marca=now.isoformat())
            except (URLError, TimeoutError, ValueError, TypeError, AttributeError) as err:
                self.exchange = dict(ok=False,error=type(err).__name__,marca=now.isoformat())
        positions = []
        for trade in orders:
            if not trade.has_open_position:
                continue
            item = dict(par=trade.pair,entrada=trade.open_rate,cantidad=trade.amount,
                        referencia_bid=None,no_realizado=None,valor_liquidacion=None)
            try:
                bid = float(book(trade.pair,1)['bids'][0][0])
                value = trade.calc_close_trade_value(bid)
                pnl = trade.calc_profit(bid).profit_abs
                if bid>0 and all(math.isfinite(x) for x in (bid,value,pnl)):
                    item.update(referencia_bid=bid,no_realizado=pnl,valor_liquidacion=value)
            except Exception:  # La lectura informativa no interfiere con el motor.
                pass
            positions.append(item)
        # Incluye órdenes pendientes, que no tienen valoración de una posición ejecutada.
        pending = any(t.has_open_orders for t in orders)
        equity = None
        free = wallet.get_free('USDT') if wallet is not None else None
        if free is not None and not pending and all(x['valor_liquidacion'] is not None for x in positions):
            equity = free+sum(x['valor_liquidacion'] for x in positions)
        snapshot_now=datetime.now(timezone.utc)
        write_snapshot(self.state, dict(marca=snapshot_now.isoformat(),conexion=self.exchange,libre=free,
            patrimonio_estimado=equity,pendientes=pending,posiciones=positions,actividad=activity))


def read_rows(path, query):
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(query)]
    except sqlite3.OperationalError:
        return []


def last_connection_failed(state):
    mark=read_json(state/'panel.json') or {}
    if mark.get('conexion',{}).get('http')==451:
        return True
    rows=read_rows(state/'memoria.sqlite',
        "SELECT datos FROM registro WHERE categoria='conexion' ORDER BY momento DESC LIMIT 1")
    return bool(rows and any(x.get('http')==451 for x in json.loads(rows[0]['datos']).values()))


def diagnostico(state, now):
    from exploracion_rotacion import ASSETS
    rows=read_rows(state/'memoria.sqlite',
        "SELECT categoria,momento,mercado,motivo,datos FROM registro WHERE categoria IN "
        "('decision_piloto','entrada_piloto') ORDER BY momento,rowid")
    return resumen(now,rows,ASSETS,(state/'PAUSA').exists())


def render(state, worker):
    now=datetime.now(timezone.utc)
    mark=read_json(state/'panel.json') or {}
    try:
        age=(now-datetime.fromisoformat(mark['marca'])).total_seconds()
    except (TypeError,ValueError,KeyError):
        age=float('inf')
    fresh=0<=age<=FRESH_SECONDS
    last=mark.get('conexion',{})
    exits=read_rows(state/'freqtrade-demo.sqlite',
        'SELECT pair,open_rate,close_rate,close_profit_abs,close_date FROM trades '
        'WHERE is_open=0 ORDER BY close_date DESC LIMIT 5')
    totals=read_rows(state/'freqtrade-demo.sqlite',
        'SELECT count(*) AS n,coalesce(sum(close_profit_abs),0) AS pnl,'
        'coalesce(sum(coalesce(fee_open_cost,0)+coalesce(fee_close_cost,0)),0) AS comisiones '
        'FROM trades WHERE is_open=0')
    event=read_rows(state/'memoria.sqlite',
        "SELECT momento,motivo,mercado FROM registro WHERE categoria IN "
        "('decision_piloto','entrada_piloto','estado_piloto') ORDER BY momento DESC LIMIT 1")
    r=totals[0] if totals else {'n':0,'pnl':0,'comisiones':0}
    def money(x):
        return f'{x:+.4f} USDT' if x is not None else 'sin dato vigente'
    if last.get('http')==451:
        connection='HTTP 451'
    elif fresh and last.get('ok'):
        connection=f"verificada, {last['latencia_ms']} ms"
    elif fresh and last:
        connection=f"no disponible ({last.get('http',last.get('error','error'))})"
    else:
        connection='sin pulso reciente'
    lines=['PUDOSKY TRADING PRO INTELIGENTE | SIMULACIÓN EXPLORATORIA DEMO',
        f'{now:%Y-%m-%d %H:%M:%S} UTC | Motor {worker} | Datos DEMO {connection}',
        f"Saldo disponible {money(mark.get('libre') if fresh else None)} | "
        f"Patrimonio virtual estimado {money(mark.get('patrimonio_estimado') if fresh else None)}",
        f"Resultado cerrado {money(r['pnl'])} | Comisiones cerradas {money(r['comisiones'])} | Cierres {r['n']}",
        f"Modo local: {'compras en pausa' if (state/'PAUSA').exists() else 'piloto autónomo'}"]
    if event:
        e=event[0]
        lines.append(f"Última decisión {e['momento']} | {e['mercado'] or 'efectivo'} | {e['motivo']}")
    d=diagnostico(state,now)
    lines.extend([
        f"Ventana de evaluación: {d['apertura_bogota']} a {d['cierre_bogota']} (Bogotá)",
        f"Evaluaciones semanales: {d['evaluaciones_semanales']} | "
        f"Oportunidades rechazadas: {d['oportunidades_rechazadas']} | "
        f"Semanas en efectivo por regla: {d['semanas_en_efectivo_por_regla']}",
        'Motivos por mercado'])
    for pair,info in d['por_mercado'].items():
        entry=f" | rechazo registrado: {info['entrada']}" if 'entrada' in info else ''
        metrics=(f" | 28d {info['retorno_28d']:+.2%}, 7d {info['retorno_7d']:+.2%}"
                 if 'retorno_28d' in info else '')
        lines.append(f"  {pair}: {info['motivo']}{metrics}{entry}")
    lines.append('Posiciones virtuales')
    for p in mark.get('posiciones',[]):
        lines.append(f"  {p['par']}  Compra {p['entrada']:.8g} | Bid {p['referencia_bid'] if fresh and p['referencia_bid'] else 'sin dato'}"
                     f" | P&L abierto {money(p['no_realizado'] if fresh else None)}")
    if not mark.get('posiciones'):
        lines.append('  Sin posiciones reportadas')
    if mark.get('pendientes') and fresh:
        lines.append('  Una orden virtual está pendiente de liquidación')
    lines.append('Últimas ventas virtuales')
    for e in exits:
        lines.append(f"  {e['close_date']}  {e['pair']}  {e['open_rate']:.8g} → {e['close_rate']:.8g}  {money(e['close_profit_abs'])}")
    if not exits:
        lines.append('  Sin ventas registradas')
    lines.extend(['','Ctrl+C detiene el piloto | piloto-motor.log conserva el detalle'])
    return '\n'.join(lines)


def start_worker(root,state,module="exploracion_rotacion.py"):
    windows=os.name=='nt'
    with (state/'piloto-motor.log').open('ab') as log:
        return subprocess.Popen([sys.executable,str(root/module),'iniciar'],
            cwd=root,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0,
            start_new_session=not windows)


def stop_worker(process):
    if process is None or process.poll() is not None:
        return
    try:
        process.send_signal(signal.CTRL_BREAK_EVENT if os.name=='nt' else signal.SIGINT)
        process.wait(timeout=12)
    except (OSError,subprocess.TimeoutExpired):
        try:
            process.terminate()
            process.wait(timeout=5)
        except (OSError,subprocess.TimeoutExpired):
            process.kill()
            process.wait(timeout=5)


def supervise(root,state,draw,*,start=None,renderer=None):
    start = start or start_worker
    renderer = renderer or render
    process=None
    delay=5
    retry_at=time.monotonic()
    started=0
    try:
        while True:
            now=time.monotonic()
            if process is None and now>=retry_at:
                (state/'panel.json').unlink(missing_ok=True)
                process=start(root,state)
                started=now
            if process is not None and (read_json(state/'panel.json') or {}).get('conexion',{}).get('http')==451:
                draw(renderer(state,'detenido por HTTP 451'))
                print('\nEl servicio restringió la ubicación. El piloto quedó detenido.')
                return 2
            code=process.poll() if process is not None else None
            if code is not None:
                if last_connection_failed(state):
                    draw(renderer(state,'detenido por HTTP 451'))
                    print('\nEl servicio restringió la ubicación. El piloto quedó detenido.')
                    return 2
                if code==0:
                    draw(renderer(state,'detenido'))
                    return 0
                process=None
                delay=5 if now-started>60 else min(delay*2,120)
                retry_at=now+delay
            label='en ejecución' if process is not None else f'reintento en {max(0,round(retry_at-now))} s'
            draw(renderer(state,label))
            time.sleep(2)
    except KeyboardInterrupt:
        return 0
    finally:
        stop_worker(process)
