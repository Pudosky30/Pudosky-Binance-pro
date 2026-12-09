"""Inicio y supervisión del piloto intradía Spot DEMO de PUDOSKY."""
from argparse import ArgumentParser
from datetime import datetime,timezone
from functools import partial
from tempfile import TemporaryDirectory
import json
import math
import os
from pathlib import Path

import panel_piloto
import pudosky
import transporte
from memoria import Memory

ROOT=Path(__file__).resolve().parent
STATE=ROOT/'estado-intradia-demo'
MARKER='pudosky-intradia-spot-demo-v1'
STRATEGY='PudoskyIntradia'
DEFAULT_STAKE=10.


def check_state(state, create=False):
    if state.is_symlink() or state.name!=STATE.name:
        raise ValueError('Estado intradía inválido')
    marker=state/'PILOTO'
    if create:
        state.mkdir(parents=True,exist_ok=True)
        if not any(state.iterdir()):
            marker.write_text(MARKER,encoding='utf-8')
    if state.exists() and (not marker.is_file() or marker.read_text(encoding='utf-8')!=MARKER
        or any((state/f).is_symlink() for f in ('PILOTO','memoria.sqlite','freqtrade-demo.sqlite'))):
        raise ValueError('Estado intradía sin marcador válido o con enlaces a otras bases')


def budget(state):
    path=state/'importe.json'
    value=float(json.loads(path.read_text())['usdt']) if path.exists() else DEFAULT_STAKE
    if not math.isfinite(value) or not 1<=value<=10:
        raise ValueError('El importe virtual debe estar entre 1 y 10 USDT')
    return value


def config(state):
    c=pudosky.config(state)
    c.update(bot_name='PUDOSKY Intradía DEMO',strategy=STRATEGY,timeframe='5m',
             max_open_trades=1,intradia_demo=MARKER,intradia_importe=budget(state))
    c['exchange']['pair_whitelist']=[]
    c['exchange']['pair_blacklist']=[r'.*(UP|DOWN|BULL|BEAR)[0-9]*/USDT',
                                    r'(USDC|FDUSD|USDP|TUSD|USDE|DAI|USD1|EUR|EURI|BRL|BUSD|RLUSD)/USDT']
    c['pairlists']=[dict(method='VolumePairList',number_assets=12,sort_key='quoteVolume',
                         min_value=10_000_000,refresh_period=900)]
    c['unfilledtimeout']={'entry':1,'exit':5,'exit_timeout_count':0,'unit':'minutes'}
    return c


def evidence():
    """La aprobación prospectiva se maneja en el código revisado, no en ajustes locales."""
    return False


def run(state=STATE):
    if any(k.startswith('FREQTRADE__') for k in os.environ):
        raise RuntimeError('Retire los overrides FREQTRADE__')
    check_state(state,create=True)
    with pudosky.single_process(state):
        report=transporte.preflight()
        now=datetime.now(timezone.utc)
        ok=all(v['ok'] for v in report.values())
        Memory(state/'memoria.sqlite').record('conexion',now,now,None,'disponible' if ok else 'demo_no_disponible',report)
        if not ok:
            print(json.dumps(report,indent=2))
            return 2
        transporte.install()
        settings=config(state)
        transporte.assert_config(settings)
        with TemporaryDirectory(prefix='pudosky-intradia-') as tmp:
            path=Path(tmp)/'config.json'
            path.write_text(json.dumps(settings),encoding='utf-8')
            from freqtrade.main import main as motor
            motor(['trade','--config',str(path),'--strategy-path',settings['strategy_path']])
    return 0


def render(state,label):
    now=datetime.now(timezone.utc)
    data=panel_piloto.read_json(state/'panel.json') or {}
    try:
        age=(now-datetime.fromisoformat(data['marca'])).total_seconds()
    except (TypeError,ValueError,KeyError):
        age=float('inf')
    fresh=0<=age<=panel_piloto.FRESH_SECONDS
    marks=data if fresh else {}
    totals=panel_piloto.read_rows(state/'freqtrade-demo.sqlite',
        'SELECT count(*) AS n,coalesce(sum(close_profit_abs),0) AS neto '
        'FROM trades WHERE is_open=0')
    r=totals[0] if totals else {'n':0,'neto':0}
    conn=data.get('conexion',{})
    conn_text=f"HTTP {conn.get('http',conn.get('error'))}" if conn and fresh else 'sin dato vigente'
    def money(v):
        return f'{v:.4f} USDT' if v is not None else 'sin dato vigente'
    lines=['PUDOSKY TRADING PRO INTELIGENTE | INTRADÍA SPOT DEMO',
           f'{now:%Y-%m-%d %H:%M:%S} UTC | Motor {label} | Binance {conn_text}',
           f"Saldo libre {money(marks.get('libre'))} | Patrimonio {money(marks.get('patrimonio_estimado'))}",
           f"Resultado cerrado {money(r['neto'])} | Cierres {r['n']} | Pausa manual {'sí' if (state/'PAUSA').exists() else 'no'}"]
    a=marks.get('actividad') or {}
    title=a.get('estado','esperando datos')
    lines.append(f"Estado {title} | Mercados analizados {len(a.get('mercados',{}))}")
    if a.get('inicio'):
        uptime=max(0,int((now-datetime.fromisoformat(a['inicio'])).total_seconds()))
        lines.append(f'Motor activo {uptime//3600}h {(uptime//60)%60}m {uptime%60}s')
    for p,d in a.get('mercados',{}).items():
        timer=''
        if d.get('confirmar'):
            left=max(0,int((datetime.fromisoformat(d['confirmar'])-now).total_seconds()))
            timer=f' | confirmar en {left}s'
        mark=d.get('vela')
        bar=(f" O {mark['open']:.7g} H {mark['high']:.7g} L {mark['low']:.7g} C {mark['close']:.7g} V {mark['volume']:.6g}"
             if mark else '')
        lines.append(f"  {p} · {d.get('regimen','?')} · {d['motivo']} · vela {d.get('cierre','—')}{bar}{timer}")
    lines.append('Posiciones virtuales')
    for v in marks.get('posiciones',[]):
        lines.append(f"  {v['par']} | entrada {v['entrada']:.8g} | P&L abierto {money(v.get('no_realizado'))}")
    exits=panel_piloto.read_rows(state/'freqtrade-demo.sqlite',
        'SELECT pair,open_rate,close_rate,close_profit_abs FROM trades WHERE is_open=0 ORDER BY close_date DESC LIMIT 4')
    for t in exits:
        lines.append(f"  Cierre {t['pair']} | {t['open_rate']:.8g} → {t['close_rate']:.8g} | {money(t['close_profit_abs'])}")
    lines.append('Ctrl+C detiene el motor | PAUSAR bloquea compras y conserva la gestión de salidas')
    return '\n'.join(lines)


def performance(state):
    sql=("SELECT pair AS mercado,substr(datetime(open_date,'-5 hours'),12,2) AS hora_bogota,"
         'count(*) AS cierres,sum(close_profit_abs>0) AS ganadas,sum(close_profit_abs<0) AS perdidas,'
         'round(sum(close_profit_abs),8) AS neto,sum(close_profit_abs+coalesce(fee_open_cost,0)+'
         'coalesce(fee_close_cost,0)) AS bruto_antes_comisiones,sum(coalesce(fee_open_cost,0)+'
         'coalesce(fee_close_cost,0)) AS comisiones FROM trades WHERE is_open=0 GROUP BY pair,hora_bogota')
    return panel_piloto.read_rows(state/'freqtrade-demo.sqlite',sql)


def main():
    p=ArgumentParser()
    p.add_argument('accion',choices=['iniciar','panel','estado','pausar','reanudar','importe'])
    p.add_argument('valor',nargs='?',type=float)
    a=p.parse_args()
    if a.accion=='iniciar':
        return run()
    check_state(STATE,create=a.accion!='estado')
    if a.accion=='estado':
        result=pudosky.status(STATE)
        result.update(experimento='intradia',evidencia_aprobada=evidence(),importe_usdt=budget(STATE),
                      panel=panel_piloto.read_json(STATE/'panel.json'),rendimiento=performance(STATE))
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif a.accion=='pausar':
        (STATE/'PAUSA').touch()
    elif a.accion=='reanudar':
        (STATE/'PAUSA').unlink(missing_ok=True)
    elif a.accion=='importe':
        if a.valor is None or not math.isfinite(a.valor) or not 1<=a.valor<=10:
            p.error('indica un importe entre 1 y 10 USDT')
        path=STATE/'importe.tmp'
        path.write_text(json.dumps({'usdt':a.valor}),encoding='utf-8')
        path.replace(STATE/'importe.json')
        print('El importe se aplica al próximo arranque del motor.')
    else:
        import subprocess
        import sys
        slot=STATE/'supervisor'
        slot.mkdir(exist_ok=True)
        def draw(message):
            if sys.stdout.isatty():
                if os.name=='nt':
                    subprocess.run(['cmd','/c','cls'],check=False)
                else:
                    print('\033[2J\033[H',end='')
            print(message,flush=True)
        with pudosky.single_process(slot):
            return panel_piloto.supervise(ROOT,STATE,draw,
              start=partial(panel_piloto.start_worker,module='intradia_runtime.py'),renderer=render)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
