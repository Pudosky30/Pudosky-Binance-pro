"""Lanzador y estado de Freqtrade DEMO sin navegador."""
import argparse
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from memoria import Memory
from politica import FEE, ROOT, load_policy
import transporte

DEFAULT = ROOT/'estado-demo'
PAIRS = ['BTC/USDT','ETH/USDT','SOL/USDT','BNB/USDT']
INITIAL = 100.


@contextmanager
def single_process(directory):
    lock = directory/'motor.pidlock'
    with lock.open('a+b') as f:
        if f.tell()==0:
            f.write(b'\0')
            f.flush()
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def config(state):
    return dict(
        bot_name='PUDOSKY DEMO', dry_run=True, dry_run_wallet=INITIAL,
        trading_mode='spot', stake_currency='USDT', stake_amount=10,
        max_open_trades=2, tradable_balance_ratio=1., fiat_display_currency='',
        timeframe='15m', fee=FEE, initial_state='running', force_entry_enable=False,
        position_adjustment_enable=False, user_data_dir=str(state),
        db_url=f'sqlite:///{(state/"freqtrade-demo.sqlite").as_posix()}',
        strategy='PudoskyInteligente', strategy_path=str(ROOT/'user_data'/'strategies'),
        pairlists=[{'method':'StaticPairList'}],
        exchange=dict(name='binance',key='',secret='',enable_ws=False,skip_pair_validation=False,
            pair_whitelist=PAIRS, pair_blacklist=[], ccxt_config=transporte.options()),
        unfilledtimeout=dict(entry=5,exit=5,exit_timeout_count=0,unit='minutes'),
        entry_pricing={'price_side':'other','use_order_book':True,'order_book_top':1},
        exit_pricing={'price_side':'other','use_order_book':True,'order_book_top':1})


def status(state):
    policy = load_policy(ROOT/'aprobacion.json')
    dbfile = state/'freqtrade-demo.sqlite'
    book = state/'memoria.sqlite'
    result = dict(modo='dry-run Spot DEMO', politica=policy.name if policy else 'efectivo',
        gasto_maximo_usdt=10,capital_inicial_usdt=INITIAL, motor_inicializado=dbfile.exists(), pausa=(state/'PAUSA').exists(),
        realizado_usdt=0., comisiones_usdt=0., aciertos=0, perdidas=0, abiertas=[], salidas=[], memoria=[], resumen_memoria=[])
    if dbfile.exists():
        with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='trades'").fetchone():
                result['abiertas'] = [dict(row) for row in db.execute(
                    'SELECT id,pair,open_date,open_rate,stake_amount,amount,fee_open_cost FROM trades WHERE is_open=1')]
                result['salidas'] = [dict(row) for row in db.execute('''
                    SELECT id,pair,open_date,close_date,open_rate,close_rate,stake_amount,
                           close_profit_abs,exit_reason,fee_open_cost,fee_close_cost
                    FROM trades WHERE is_open=0 ORDER BY close_date DESC LIMIT 20''')]
                stats = db.execute('''SELECT
                    coalesce(sum(CASE WHEN is_open=0 THEN close_profit_abs ELSE 0 END),0),
                    coalesce(sum(coalesce(fee_open_cost,0)+coalesce(fee_close_cost,0)),0),
                    count(CASE WHEN is_open=0 AND close_profit_abs>0 THEN 1 END),
                    count(CASE WHEN is_open=0 AND close_profit_abs<0 THEN 1 END) FROM trades''').fetchone()
                result.update(realizado_usdt=stats[0],comisiones_usdt=stats[1],
                              aciertos=stats[2],perdidas=stats[3])
    result['capital_virtual_contable_usdt'] = INITIAL+result['realizado_usdt']
    result['evidencia_historica'] = json.loads((ROOT/'conocimiento'/'catalogo.json').read_bytes())['descartadas']
    result['saldo_motor_ultimo'] = None
    if book.exists():
        memory = Memory(book)
        result['memoria'] = memory.recent()
        result['resumen_memoria'] = memory.counts()
        with closing(memory.connect()) as db:
            row = db.execute("SELECT momento,datos FROM registro WHERE categoria='saldo' ORDER BY momento DESC LIMIT 1").fetchone()
            if row:
                result['saldo_motor_ultimo'] = {'momento':row[0],**json.loads(row[1])}
    return result


def run(state):
    # Rechazar overrides de Freqtrade antes de preparar el proceso.
    overridden = sorted(k for k in os.environ if k.startswith('FREQTRADE__'))
    if overridden:
        raise RuntimeError('Quite las variables FREQTRADE__ antes de iniciar PUDOSKY')
    with single_process(state):
        book = Memory(state/'memoria.sqlite')
        report = transporte.preflight()
        now = datetime.now(timezone.utc)
        ready = all(x['ok'] for x in report.values())
        book.record('conexion',now,now,None,'disponible' if ready else 'demo_no_disponible',report)
        if not ready:
            print(json.dumps(report,indent=2))
            print('Arranque bloqueado. Revise la conexión DEMO desde su equipo.')
            return 2
        transporte.install()
        settings = config(state)
        transporte.assert_config(settings)
        with tempfile.TemporaryDirectory(prefix='pudosky-demo-') as tmp:
            file = Path(tmp)/'demostracion.json'
            file.write_text(json.dumps(settings),encoding='utf-8')
            from freqtrade.main import main as freqtrade_main
            freqtrade_main(['trade','--config',str(file),'--strategy-path',settings['strategy_path']])
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('comando',choices=['iniciar','diagnostico','estado','pausar','reanudar'])
    cli.add_argument('--estado',type=Path,default=DEFAULT)
    a = cli.parse_args()
    state = a.estado.resolve()
    if a.comando=='estado':
        print(json.dumps(status(state),ensure_ascii=False,indent=2))
        return 0
    if a.comando=='diagnostico':
        report = transporte.preflight()
        print(json.dumps(report,indent=2))
        return 0 if all(x['ok'] for x in report.values()) else 2
    state.mkdir(parents=True,exist_ok=True)
    if a.comando=='pausar':
        (state/'PAUSA').touch()
        print('Nuevas compras virtuales pausadas. Se gestionan las salidas existentes.')
        return 0
    if a.comando=='reanudar':
        (state/'PAUSA').unlink(missing_ok=True)
        print('Pausa manual retirada. La política de admisión se mantiene.')
        return 0
    return run(state)


if __name__=='__main__':
    raise SystemExit(main())
