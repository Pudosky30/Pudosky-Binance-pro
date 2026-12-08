from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import panel_piloto as panel
from memoria import Memory

NOW = datetime.now(timezone.utc)


class Panel(unittest.TestCase):
    def test_pnl_marked_to_bid_and_virtual_equity(self):
        with TemporaryDirectory() as folder, patch('transporte.get_json',return_value={'serverTime':1}):
            state=Path(folder)
            wallet=SimpleNamespace(get_free=lambda asset:90.0)
            trade=SimpleNamespace(pair='XTZ/USDT',open_rate=1.,amount=10.,has_open_position=True,
                has_open_orders=False,calc_close_trade_value=lambda rate:10*rate*.999,
                calc_profit=lambda rate:SimpleNamespace(profit_abs=10*rate*.999-10.01))
            panel.Monitor(state).update(NOW,wallet,[trade],lambda pair,n:{'bids':[[1.1,500]]})
            mark=panel.read_json(state/'panel.json')
            self.assertAlmostEqual(mark['patrimonio_estimado'],100.989)
            self.assertAlmostEqual(mark['posiciones'][0]['no_realizado'],.979)
            self.assertIn('+0.9790 USDT',panel.render(state,'en ejecución'))
            mark['marca']=(NOW-timedelta(seconds=60)).isoformat()
            panel.write_snapshot(state,mark)
            self.assertNotIn('+0.9790 USDT',panel.render(state,'en ejecución'))
            self.assertIn('sin pulso reciente',panel.render(state,'en ejecución'))

    def test_quote_unavailable_is_not_zero_pnl(self):
        with TemporaryDirectory() as folder,patch('transporte.get_json',return_value={'serverTime':1}):
            state=Path(folder)
            wallet=SimpleNamespace(get_free=lambda asset:90.0)
            trade=SimpleNamespace(pair='XTZ/USDT',open_rate=1.,amount=10.,
                                  has_open_position=True,has_open_orders=False)
            panel.Monitor(state).update(NOW,wallet,[trade],lambda pair,n:{'bids':[]})
            s=panel.read_json(state/'panel.json')
            self.assertIsNone(s['posiciones'][0]['no_realizado'])
            self.assertIsNone(s['patrimonio_estimado'])

    def test_exit_451_never_restarts(self):
        with TemporaryDirectory() as folder:
            state=Path(folder)
            Memory(state/'memoria.sqlite').record('conexion',NOW,NOW,None,'demo_no_disponible',
                {'reloj':{'http':451,'ok':False}})
            proc=SimpleNamespace(poll=lambda:2)
            output=[]
            with patch.object(panel,'start_worker',return_value=proc) as start:
                self.assertEqual(panel.supervise(state,state,output.append),2)
                self.assertEqual(start.call_count,1)
                self.assertIn('HTTP 451',output[-1])

    def test_retry_after_transient_worker_exit(self):
        with TemporaryDirectory() as folder:
            state=Path(folder)
            failed=SimpleNamespace(poll=lambda:1)
            exited=SimpleNamespace(poll=lambda:0)
            with patch.object(panel,'start_worker',side_effect=[failed,exited]) as start,                  patch.object(panel.time,'monotonic',side_effect=[0,0,12]),                  patch.object(panel.time,'sleep',return_value=None):
                self.assertEqual(panel.supervise(state,state,lambda _ :None),0)
                self.assertEqual(start.call_count,2)


if __name__=='__main__':
    unittest.main()
