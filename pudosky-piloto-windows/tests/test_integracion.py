"""Pruebas de contrato con Freqtrade instalado y transporte aislado."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

import pandas as pd

from memoria import Memory
from mercado import daily_features, features
import politica
import pudosky
import transporte

HERE = Path(__file__).resolve().parent
NOW = datetime(2026,12,8,14,0,tzinfo=timezone.utc)


def fixture(url,method='GET',headers=None,body=None):
    transporte.permit(url,method,headers,body)
    p = urlsplit(url)
    if p.path.endswith('exchangeInfo'):
        return json.loads((HERE/'mercados-fixture.json').read_bytes())
    if p.path.endswith('depth'):
        return {'lastUpdateId':1,'bids':[['100','10']],'asks':[['100.10','10']]}
    if p.path.endswith('time'):
        return {'serverTime':int(NOW.timestamp()*1000)}
    if p.path.endswith('klines'):
        args = parse_qs(p.query)
        step = 3_600_000 if args['interval']==['1h'] else 900_000
        until = int(datetime.now(timezone.utc).timestamp()*1000)//step*step
        first = int(args.get('startTime',[until-1000*step])[0])
        limit = int(args.get('limit',[200])[0])
        return [[n,'100','101','99','100.1','1000',n+step-1,'100000',100,'500','50000','0']
                for n in range(first,min(until,first+limit*step),step)]
    raise AssertionError(url)


class Guards(unittest.TestCase):
    def test_http_and_approval_fail_closed(self):
        transporte.permit(transporte.ORIGIN+'/api/v3/time')
        for url,method in ((transporte.ORIGIN+'/api/v3/order','POST'),
                           (transporte.ORIGIN+'/api/v3/account','GET'),
                           ('https://api.binance.com/api/v3/time','GET'),
                           ('https://demo-api.binance.com.evil.example/api/v3/time','GET')):
            with self.assertRaises(ValueError):
                transporte.permit(url,method)
        self.assertIsNone(politica.load_policy(politica.ROOT/'aprobacion.json'))
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/'aprobacion.json'
            p.write_text(json.dumps({'schema':1,'aprobadas':[{'id':'estrategia_perdedora','revisor':'prueba'}]}))
            with self.assertRaises(ValueError):
                politica.load_policy(p)

    def test_fecha_reservada_offset_y_pausa(self):
        self.assertFalse(politica.is_reserved(datetime.fromisoformat('2026-12-06T18:59:00-05:00')))
        self.assertTrue(politica.is_reserved(datetime.fromisoformat('2026-12-06T19:00:00-05:00')))
        trades = [SimpleNamespace(close_date_utc=NOW-timedelta(hours=i),close_profit_abs=-.1)
                  for i in (3,4,5)]
        self.assertTrue(politica.consecutive_pause(trades,NOW))
        self.assertFalse(politica.consecutive_pause(trades,NOW+timedelta(days=1)))
        p = politica.Approved(politica.STRATEGY,.002)
        self.assertLess(politica.expected_edge(p,.0025),.002)

    def test_memoria_persistente_deduplicada(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/'db.sqlite'
            for _ in range(2):
                Memory(p).record('cierre','BTC:vela1',NOW,'BTC/USDT','sin_validacion')
            self.assertEqual(Memory(p).counts()[0]['total'],1)

    def test_contexto_cerrado_y_dia_incompleto(self):
        hours = pd.date_range('2025-01-01',periods=960,freq='1h',tz='UTC')
        h = pd.DataFrame(dict(open=100.,high=101.,low=99.,close=100.,volume=1.),index=hours)
        decision = hours[-25]
        a = features(h,h,h).loc[:decision]
        changed = h.copy()
        changed.loc[decision:,'close'] = 200.
        b = features(changed,changed,changed).loc[:decision]
        pd.testing.assert_frame_equal(a,b)
        missing = h.copy()
        missing.loc[hours[846],:] = float('nan')
        self.assertTrue(pd.isna(daily_features(missing).loc[hours[864],'close']))


class OfficialEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        transporte.install()

    def test_real_freqtrade_bot_configuration_and_orders(self):
        from freqtrade.commands import Arguments
        from freqtrade.configuration import Configuration
        from freqtrade.freqtradebot import FreqtradeBot
        from freqtrade.enums import ExitCheckTuple, ExitType
        from freqtrade.persistence import Trade
        with TemporaryDirectory() as tmp, patch('transporte.get_json',side_effect=fixture) as routed:
            state = Path(tmp)
            settings = pudosky.config(state)
            file = state/'config.json'
            file.write_text(json.dumps(settings))
            args = Arguments(['trade','--config',str(file)]).get_parsed_arg()
            loaded = Configuration(args).get_config()
            self.assertTrue(loaded['dry_run'])
            bot = FreqtradeBot(loaded)
            try:
                self.assertIsNone(bot.strategy.policy)
                bot.process()
                bot.process()
                opened = pudosky.status(state)
                self.assertEqual(opened['abiertas'],[])
                self.assertEqual(opened['capital_virtual_contable_usdt'],100)
                self.assertIn('sin_estrategia_validada', {x['motivo'] for x in opened['resumen_memoria']})
                buy = bot.exchange.create_order(pair='BTC/USDT',ordertype='limit',side='buy',
                        amount=.0998,rate=100.10,leverage=1.)
                self.assertEqual(buy['status'],'closed')
                self.assertTrue(buy['id'].startswith('dry_run_buy_'))
                self.assertLessEqual(buy['cost']+buy['fee']['cost'],10)
                sold = bot.exchange.create_order(pair='BTC/USDT',ordertype='market',side='sell',
                        amount=buy['filled'],rate=100.,leverage=1.)
                self.assertTrue(sold['id'].startswith('dry_run_sell_'))
                self.assertGreater(sold['fee']['cost'],0)
                self.assertFalse(bot.execute_entry('BTC/USDT',10,price=100.1))
                # Control positivo deliberado con datos ficticios. Nunca en la configuración entregada.
                with patch.object(bot.strategy,'confirm_trade_entry',return_value=True):
                    self.assertTrue(bot.execute_entry('BTC/USDT',10,price=100.1))
                [trade] = Trade.get_trades_proxy(is_open=True)
                self.assertTrue(bot.execute_trade_exit(trade,100.,
                    ExitCheckTuple(ExitType.EXIT_SIGNAL,'prueba_persistencia')))
                Trade.commit()
                final = pudosky.status(state)
                self.assertEqual(final['abiertas'],[])
                self.assertEqual(len(final['salidas']),1)
                self.assertLess(final['realizado_usdt'],0)
                self.assertEqual(final['perdidas'],1)
                self.assertGreater(final['comisiones_usdt'],0)
                self.assertTrue(routed.call_count>2)
            finally:
                bot.cleanup()


if __name__=='__main__':
    unittest.main()
