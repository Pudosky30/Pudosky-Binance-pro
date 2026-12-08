from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import pandas as pd
from freqtrade.commands import Arguments
from freqtrade.configuration import Configuration
from freqtrade.enums import ExitCheckTuple, ExitType
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Trade

import exploracion_rotacion as pilot
from pudosky import status
import transporte
from user_data.strategies.RotacionExploratoria import TAG, closed_prices

MONDAY=datetime(2026,12,7,0,4,tzinfo=timezone.utc)
WEEK=MONDAY.replace(minute=0)
MARKET=Path(__file__).with_name('mercados-rotacion-fixture.json')


def series():
    dates=pd.date_range(WEEK-timedelta(days=30),periods=31,freq='1D')
    return {s:pd.DataFrame({'date':dates,'close':[100.+(i+1)*j for j in range(31)]})
            for i,s in enumerate(('BTC',*pilot.ASSETS))}


def fixture(url,method='GET',headers=None,body=None):
    transporte.permit(url,method,headers,body)
    path=urlsplit(url).path
    if path.endswith('exchangeInfo'):
        return json.loads(MARKET.read_bytes())
    if path.endswith('depth'):
        return {'lastUpdateId':1,'bids':[['1','1000']],'asks':[['1.001','1000']]}
    if path.endswith('time'):
        return {'serverTime':int(MONDAY.timestamp()*1000)}
    raise AssertionError(url)


class Pilot(unittest.TestCase):
    def test_frozen_ignores_partial_and_requires_each_market(self):
        d=series()
        self.assertEqual(closed_prices(d,WEEK),('XTZ','comprar'))
        d['BTC'].loc[30,'close']=.1
        self.assertEqual(closed_prices(d,WEEK),('XTZ','comprar'))
        d['ATOM']=d['ATOM'].drop(index=28)
        self.assertEqual(closed_prices(d,WEEK),(None,'velas_no_verificadas'))

    def test_state_cannot_adopt_other_database(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/pilot.STATE.name
            path.mkdir()
            (path/'freqtrade-demo.sqlite').touch()
            with self.assertRaises(ValueError):
                pilot.check_state(path,create=True)

    def test_official_engine_virtual_cycle_and_audit(self):
        transporte.install()
        with TemporaryDirectory() as temp,patch('transporte.get_json',side_effect=fixture):
            state=Path(temp)/pilot.STATE.name
            pilot.check_state(state,create=True)
            config_path=Path(temp)/'config.json'
            config_path.write_text(json.dumps(pilot.config(state)))
            args=Arguments(['trade','--config',str(config_path)]).get_parsed_arg()
            engine=FreqtradeBot(Configuration(args).get_config())
            try:
                data=series()
                with patch.object(engine.dataprovider,'get_pair_dataframe',side_effect=lambda pair,timeframe:
                                  data[pair.split('/')[0]]):
                    engine.strategy.bot_loop_start(MONDAY)
                self.assertEqual(engine.strategy.selected,'XTZ')
                candles=pd.DataFrame({'date':[WEEK-timedelta(minutes=5)]})
                flags=engine.strategy.populate_entry_trend(candles,{'pair':'XTZ/USDT'})
                self.assertEqual(flags.enter_long.iat[-1],1)
                with patch('freqtrade.freqtradebot.datetime') as clock:
                    clock.now.return_value=MONDAY
                    self.assertTrue(engine.execute_entry('XTZ/USDT',10,price=1.001,enter_tag=TAG))
                    self.assertFalse(engine.strategy.confirm_trade_entry('XTZ/USDT','limit',9.,1.001,
                                                                        'GTC',MONDAY,TAG,'long'))
                [trade]=Trade.get_trades_proxy(is_open=True)
                self.assertLessEqual(trade.stake_amount*(1+trade.fee_open),10)
                self.assertIsNone(engine.strategy.custom_exit('XTZ/USDT',trade,MONDAY,1,0))
                next_week=WEEK+timedelta(days=7)
                self.assertEqual(engine.strategy.custom_exit('XTZ/USDT',trade,next_week,1,0),'rebalanceo_semanal')
                self.assertTrue(engine.execute_trade_exit(trade,1.,ExitCheckTuple(ExitType.CUSTOM_EXIT,'rebalanceo_semanal')))
                Trade.commit()
                report=status(state)
                self.assertEqual(len(report['salidas']),1)
                self.assertGreater(report['comisiones_usdt'],0)
                self.assertEqual(report['abiertas'],[])
                self.assertIn('liquidacion_pendiente',{r['motivo'] for r in report['resumen_memoria']})
            finally:
                engine.cleanup()


if __name__=='__main__':
    unittest.main()
