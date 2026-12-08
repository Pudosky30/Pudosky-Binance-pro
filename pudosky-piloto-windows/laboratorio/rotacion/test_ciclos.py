"""Pruebas de regresión del rebalanceo y conciliación con las simulaciones."""
from argparse import ArgumentParser
import json
from pathlib import Path
from unittest.mock import patch
import unittest

import numpy as np
import pandas as pd
from ccxt import TICK_SIZE
from freqtrade.enums import RunMode
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.persistence import LocalTrade

from ciclos_estudio import COSTS, SYMBOLS, features
from rebalanceo import RebalanceoHistorico


class RebalanceTests(unittest.TestCase):
    def test_no_venta_no_compra(self):
        engine = object.__new__(RebalanceoHistorico)
        engine.get_pair_precision = lambda *args:(.01,TICK_SIZE)
        t = pd.Timestamp('2020-01-13',tz='UTC')
        row = (t,1.053,1.50,.40,1.20,1,1,0,0,None,None)
        with patch.object(LocalTrade,'bt_open_open_trade_count',1),patch.object(Backtesting,'backtest_loop') as run:
            engine.backtest_loop(row,'ETC/USDT',t,'long',True)
            self.assertEqual(run.call_count,1)
            args = run.call_args.args
            self.assertEqual(args[0][1:5],(1.05,1.05,1.05,1.05))
            self.assertEqual(args[0][5:7],(0,1))
            self.assertEqual(args[-2:],(None,False))

    def test_sale_primero_y_recompra_sin_datos_diarios_futuros(self):
        engine = object.__new__(RebalanceoHistorico)
        engine.get_pair_precision = lambda *args:(.0001,TICK_SIZE)
        t = pd.Timestamp('2020-01-13',tz='UTC')
        row = (t,.08176,.12,.07,.09,1,1,0,0,None,None)
        calls = []
        def visit(candidate,pair,time,direction,may_buy):
            calls.append((candidate,pair,time,direction,may_buy))
            if len(calls)==1:
                LocalTrade.bt_open_open_trade_count = 0
        with patch.object(LocalTrade,'bt_open_open_trade_count',1),patch.object(Backtesting,'backtest_loop',side_effect=visit):
            engine.backtest_loop(row,'XLM/USDT',t,'long',True)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0][0][1:5],(.0818,)*4)
        self.assertEqual(calls[1][0][1:5],(.0818,)*4)
        self.assertEqual(calls[0][0][5:7],(0,1))
        self.assertEqual(calls[1][0][5:7],(1,0))

    def test_solo_offline(self):
        with self.assertRaises(ValueError):
            RebalanceoHistorico(dict(runmode=RunMode.DRY_RUN,dry_run=True,
                                    trading_mode='spot',max_open_trades=1))

    def test_senal_solo_historica(self):
        dates = pd.date_range('2019-10-01',periods=120,tz='UTC')
        data = {s:pd.DataFrame({'close':np.arange(120.)+100+i},index=dates)
                for i,s in enumerate(SYMBOLS)}
        before = features(data)
        for f in data.values():
            f.loc[dates[110]:,'close'] *= .1
        for a,b in zip(before,features(data)):
            self.assertTrue(a.loc[:dates[110]].equals(b.loc[:dates[110]]))


def reconcile(root):
    control = pd.read_csv(root/'control/freqtrade-paridad.csv')
    old = pd.read_csv(root/'control/freqtrade.csv')
    assert (old.operaciones_freqtrade==6).all()
    assert (control.operaciones_freqtrade==12).all() and (control.coinciden==12).all()
    out = root/'resultados'
    result = pd.read_csv(out/'resumen.csv').set_index(['regla','escenario']).sort_index()
    native = pd.read_csv(out/'freqtrade-paridad.csv').set_index(['regla','escenario']).sort_index()
    assert (native.operaciones_plan==native.operaciones_freqtrade).all()
    assert (native.operaciones_plan==native.coinciden).all()
    trades = pd.read_csv(out/'operaciones.csv')
    with_costs = trades.neto+trades.comisiones+trades.spread+trades.deslizamiento
    np.testing.assert_allclose(with_costs,trades.bruto,atol=1e-10)
    grouped = trades.groupby(['regla','escenario']).neto.sum()
    np.testing.assert_allclose(result.neto,grouped,atol=1e-10)
    monthly = pd.read_csv(out/'mensual.csv')
    np.testing.assert_allclose(result.neto,monthly.groupby(['regla','escenario']).neto.sum(),atol=1e-10)
    assert not result.criterios_preliminares.any()
    for section in ('control','resultados'):
        fills = pd.read_csv(root/section/'operaciones-freqtrade-paridad.csv')
        for label,(fee,spread,slip) in COSTS.items():
            data = fills[fills.escenario==label]
            effective = (1+fee)*(1+spread/2+slip)-1
            charge = data.cantidad*data.precio_entrada*(1+effective)
            settled = data.cantidad*data.precio_salida*(1-effective)
            np.testing.assert_allclose(settled-charge,data.neto,atol=1e-8,rtol=0)
            assert (charge<=10+1e-9).all()
    policy = Path(__file__).resolve().parents[2]/'aprobacion.json'
    assert json.loads(policy.read_text())['aprobadas']==[]
    print('Conciliados el control 12/12, todas las fechas externas, los costes, la serie mensual y la política vacía.')


if __name__=='__main__':
    parser = ArgumentParser()
    parser.add_argument('--evidencia',type=Path)
    a = parser.parse_args()
    if a.evidencia:
        reconcile(a.evidencia)
    unittest.main(argv=[__file__],verbosity=2)
