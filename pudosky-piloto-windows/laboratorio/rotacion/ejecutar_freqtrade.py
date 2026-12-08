"""Contraste mecánico con Freqtrade oficial, sin peticiones desde el motor."""
import argparse
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from freqtrade.enums import RunMode
from freqtrade.optimize.backtesting import Backtesting
from urllib.parse import urlsplit

from investigar import HERE, FINAL, COSTS, load, write_csv, Memory
import pudosky
import transporte
from rebalanceo import RebalanceoHistorico


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--datos',type=Path,required=True)
    cli.add_argument('--salida',type=Path,required=True)
    cli.add_argument('--mercados',type=Path,required=True)
    cli.add_argument('--modo', choices=['corregido','nativo'], default='corregido')
    cli.add_argument('--original-semanal', action='store_true')
    a = cli.parse_args()
    plans = json.loads((a.salida/'planes.json').read_bytes())
    if a.original_semanal:
        plans = {'original:7':plans['original:7']}
    market_snapshot = json.loads(a.mercados.read_bytes())
    run(load(a.datos,FINAL[1]),plans,market_snapshot,a.salida,*FINAL,a.modo)


def run(prices, plans, market_snapshot, output, start, exclusive_end, mode='corregido'):
    import pandas as pd
    db = Memory(output/'memoria-laboratorio.sqlite')
    last = pd.Timestamp(exclusive_end)-pd.Timedelta(days=1)
    timerange = f'{pd.Timestamp(start):%Y%m%d}-{last:%Y%m%d}'
    book = []
    native_tape = []
    transporte.install()

    def offline(url,method='GET',headers=None,body=None):
        transporte.permit(url,method,headers,body)
        if urlsplit(url).path!='/api/v3/exchangeInfo':
            raise AssertionError(f'Solicitud de red no prevista: {url}')
        return market_snapshot

    with tempfile.TemporaryDirectory(prefix='pudosky-rotacion-ft-') as tmp, patch('transporte.get_json',side_effect=offline):
        state = Path(tmp)
        for label,(fee,spread,slip) in COSTS.items():
            fr = spread/2+slip
            effective = (1+fee)*(1+fr)-1 if mode=='corregido' else fee+fr
            conf = pudosky.config(state)
            conf.update(strategy='SoloHistorico',strategy_path=str(HERE),timeframe='1d',
                stake_amount=10/(1+effective),max_open_trades=1,fee=effective,
                user_data_dir=state,runmode=RunMode.BACKTEST,timerange=timerange,datadir=state,
                export='none',backtest_cache='none',rotacion_plan=[],enable_protections=False)
            conf['exchange']['pair_whitelist'] = [s+'/USDT' for s in prices]
            engine = (RebalanceoHistorico if mode=='corregido' else Backtesting)(conf)
            try:
                strategy = engine.strategylist[0]
                for key,orders in plans.items():
                    conf['rotacion_plan'] = orders
                    strategy.config['rotacion_plan'] = orders
                    raw = {s+'/USDT':v.drop(columns=['quote']).rename_axis('date').reset_index()
                           for s,v in prices.items()}
                    engine.backtest_one_strategy(strategy,raw,engine.timerange)
                    results = engine.all_bt_content['SoloHistorico']
                    frame = results['results']
                    pnl = float(frame.profit_abs.sum()) if len(frame) else 0.
                    if len(frame):
                        native_tape.extend(dict(regla=key,escenario=label,mercado=r.pair,
                            entrada=str(r.open_date.date()),salida=str(r.close_date.date()),
                            precio_entrada=r.open_rate,precio_salida=r.close_rate,cantidad=r.amount,
                            neto=r.profit_abs,motivo=r.exit_reason) for r in frame.itertuples())
                    expected = {(r['activo']+'/USDT',r['entrada'],r['salida']) for r in orders}
                    native = {(r.pair,str(r.open_date.date()),str(r.close_date.date()))
                              for r in frame.itertuples()}
                    row = dict(regla=key,escenario=label,operaciones_plan=len(expected),
                               operaciones_freqtrade=len(native),coinciden=len(expected&native),
                               senales_rechazadas=int(results.get('rejected_signals',0)),neto=pnl)
                    book.append(row)
                    db.record('freqtrade_historico' if mode=='nativo' else 'freqtrade_paridad',
                              f'{key}:{label}',next(iter(prices.values())).index[-1],None,label,row)
            finally:
                engine.cleanup()
    suffix = '-paridad' if mode=='corregido' else ''
    write_csv(output/f'freqtrade{suffix}.csv',book)
    if native_tape:
        write_csv(output/f'operaciones-freqtrade{suffix}.csv',native_tape)
    print('Contrastes ejecutados por Freqtrade:',len(book))


if __name__=='__main__':
    main()
