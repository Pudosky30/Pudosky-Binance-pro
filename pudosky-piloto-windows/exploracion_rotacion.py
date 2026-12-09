"""PUDOSKY | piloto técnico de la candidata semanal, exclusivamente DEMO."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import tempfile

from memoria import Memory
import pudosky
import transporte

ROOT=Path(__file__).resolve().parent
STATE=ROOT/'estado-rotacion-exploratoria'
ASSETS=('ATOM','ETC','XLM','XTZ')
MARK='piloto-rotacion-demospot-v1'


def config(state):
    data=pudosky.config(state)
    data.update(bot_name='PUDOSKY rotacion exploratoria',strategy='RotacionExploratoria',
        timeframe='5m',max_open_trades=1,initial_state='running',
        rotacion_exploratoria=MARK)
    data['exchange']['pair_whitelist']=[s+'/USDT' for s in ASSETS]
    return data


def check_state(state,create=False):
    if state.is_symlink() or state.name!=STATE.name:
        raise ValueError('El piloto necesita su propia carpeta de estado')
    marker=state/'PILOTO'
    if create:
        state.mkdir(parents=True,exist_ok=True)
        if not any(state.iterdir()):
            marker.write_text(MARK,encoding='utf-8')
    if state.exists() and (not marker.is_file() or marker.read_text(encoding='utf-8')!=MARK):
        raise ValueError('Carpeta reservada para el piloto sin marcador válido')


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
        with tempfile.TemporaryDirectory(prefix='pudosky-rotacion-demo-') as tmp:
            target=Path(tmp)/'config.json'
            target.write_text(json.dumps(settings))
            from freqtrade.main import main as motor
            motor(['trade','--config',str(target),'--strategy-path',settings['strategy_path']])
    return 0


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('modo',choices=['iniciar','estado','pausar','reanudar','panel'])
    a=p.parse_args()
    if a.modo=='iniciar':
        return run()
    if a.modo=='panel':
        check_state(STATE,create=True)
        from panel_piloto import supervise
        import subprocess
        import sys
        folder=STATE/'supervisor'
        folder.mkdir(exist_ok=True)
        def draw(message):
            if sys.stdout.isatty():
                if os.name=='nt':
                    subprocess.run(['cmd','/c','cls'],check=False)
                else:
                    print('\033[2J\033[H',end='')
            print(message,flush=True)
        try:
            with pudosky.single_process(folder):
                return supervise(ROOT,STATE,draw)
        except (PermissionError,BlockingIOError):
            print('Ya hay un panel del piloto abierto.')
            return 1
    check_state(STATE,create=a.modo!='estado')
    if a.modo=='estado':
        from panel_piloto import diagnostico
        snapshot=pudosky.status(STATE)
        snapshot['evaluacion_semanal']=diagnostico(STATE,datetime.now(timezone.utc))
        snapshot.update(politica='piloto exploratorio aislado',participantes=ASSETS,
                        candidata='fuerza relativa, momentum y efectivo',cuenta='virtual DEMO')
        print(json.dumps(snapshot,indent=2,ensure_ascii=False))
    elif a.modo=='pausar':
        (STATE/'PAUSA').touch()
    else:
        (STATE/'PAUSA').unlink(missing_ok=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
