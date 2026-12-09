import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs

import numpy as np
import pandas as pd

import intradia_runtime as runtime
from intradia_reglas import BASE_FRICTION,FEE,features,order_plan,pause_reason,confirmed
from user_data.strategies.PudoskyIntradia import PudoskyIntradia
from pudosky import status
import transporte

NOW=(pd.Timestamp.now(tz="UTC").floor("5min")-pd.Timedelta(minutes=5)).to_pydatetime()+timedelta(seconds=10)
FIXTURE=Path(__file__).with_name('mercados-rotacion-fixture.json')
SIGNAL={'low':.992,'atr':.01,'close':1.001,'resistance':1.1,'vrel':2.}


def market_fixture(url,method='GET',headers=None,body=None):
    transporte.permit(url,method,headers,body)
    path=urlsplit(url).path
    if path.endswith('exchangeInfo'):
        return json.loads(FIXTURE.read_bytes())
    if path.endswith('depth'):
        return {'lastUpdateId':123,'bids':[['1.000','1000']],'asks':[['1.001','1000']]}
    if path.endswith('time'):
        return {'serverTime':int(datetime.now(timezone.utc).timestamp()*1000)}
    if path.endswith('24hr'):
        markets=json.loads(FIXTURE.read_bytes())['symbols']
        return [dict(symbol=m['symbol'],quoteVolume='20000000' if m['symbol'] in ('BTCUSDT','XTZUSDT') else '1000',
                     bidQty='1000',bidPrice='1.0',askPrice='1.001',volume='1000',lastPrice='1.001',closeTime=int(NOW.timestamp()*1000))
                for m in markets]
    if path.endswith('klines'):
        q=parse_qs(urlsplit(url).query)
        top=int(datetime.now(timezone.utc).timestamp()*1000)//300000*300000
        start=int(q.get('startTime',[top-700*300000])[0])
        limit=int(q.get('limit',[1000])[0])
        return [[i,'1.0','1.01','0.99','1.001','100000',i+299999,'100000',100,'50000','50000','0']
                for i in range(start,min(top,start+limit*300000),300000)]
    raise AssertionError(url)


class Rules(TestCase):
    def test_stop_target_and_revalidation(self):
        plan,_=order_plan(SIGNAL,1.001)
        self.assertAlmostEqual(plan.net_rr,2)
        self.assertAlmostEqual(plan.loss_fraction,
           1-plan.stop*(1-FEE)*(1-BASE_FRICTION)/(1.001*(1+FEE)*(1+BASE_FRICTION)))
        self.assertGreater(plan.stop,1.001*.97)
        self.assertEqual(order_plan(SIGNAL,1.02)[1],'precio_desplazado')
        self.assertTrue(confirmed(SIGNAL,dict(bull=True,close=1.002,open=1.,volume=1.)))
        self.assertFalse(confirmed(SIGNAL,dict(bull=True,close=.999,open=1.,volume=1.)))

    def test_loss_gate_and_local_reset(self):
        midday=datetime(2026,12,9,17,tzinfo=timezone.utc)
        closed=[(midday-timedelta(hours=i),-.1) for i in range(1,4)]
        self.assertEqual(pause_reason(closed,midday),'tres_perdidas_consecutivas')
        self.assertEqual(pause_reason([(midday-timedelta(hours=1),-2.01)],midday),'limite_perdida_diaria')
        self.assertIsNone(pause_reason(closed,midday+timedelta(days=1)))
        spanning=[(midday-timedelta(days=2),-.3),(midday-timedelta(days=1),-.2),(midday-timedelta(minutes=1),-.1)]
        self.assertEqual(PudoskyIntradia._lock_reason(spanning,midday),'tres_perdidas_consecutivas')
        self.assertIsNone(PudoskyIntradia._lock_reason(spanning,midday+timedelta(days=1)))
        self.assertEqual(PudoskyIntradia._lock_reason([(midday-timedelta(days=10),-11.)],midday),'reserva_capital_90_usdt')

    def test_clock_no_future_or_missing(self):
        slot=pd.Timestamp(NOW).floor('5min')
        t=pd.date_range(slot-timedelta(minutes=5*624),periods=625,freq='5min',tz='UTC')
        middle=np.linspace(1,2,len(t))
        f=pd.DataFrame(dict(date=t,open=middle,high=middle+.01,low=middle-.01,
                            close=middle+.001,volume=1e6))
        old=PudoskyIntradia.analyzed(f,slot)
        self.assertIsNotNone(old)
        f.loc[f.index[-1],'close']=100.
        pd.testing.assert_frame_equal(PudoskyIntradia.analyzed(f,slot),old)
        self.assertIsNone(PudoskyIntradia.analyzed(f.drop(f.index[-2]),slot))
        f.loc[f.index[-2],'volume']=0.
        self.assertIsNone(PudoskyIntradia.analyzed(f,slot))


class Motor(TestCase):
    def test_paper_trade_scanner_pause_persistence(self):
        from freqtrade.commands import Arguments
        from freqtrade.configuration import Configuration
        from freqtrade.enums import ExitCheckTuple,ExitType
        from freqtrade.freqtradebot import FreqtradeBot
        from freqtrade.persistence import Trade
        transporte.install()
        with TemporaryDirectory() as tmp,patch('transporte.get_json',side_effect=market_fixture):
            state=Path(tmp)/runtime.STATE.name
            runtime.check_state(state,create=True)
            file=Path(tmp)/'config.json'
            file.write_text(json.dumps(runtime.config(state)))
            loaded=Configuration(Arguments(['trade','--config',str(file)]).get_parsed_arg()).get_config()
            engine=FreqtradeBot(loaded)
            try:
                pilot=engine.strategy
                self.assertFalse(pilot.approved)
                self.assertEqual(set(engine.pairlists.whitelist),{'XTZ/USDT','BTC/USDT'})
                engine.process()
                self.assertEqual(Trade.get_trades_proxy(is_open=True),[])
                pilot.choice=('XTZ/USDT',SIGNAL,'test_only_signal')
                pilot.slot=pd.Timestamp(NOW).floor('5min')
                tag='retroceso_intradía'
                self.assertFalse(pilot._admit('XTZ/USDT',9.8,1.001,NOW,tag,'long'))
                # Activación estrictamente local al escenario de prueba.
                pilot.approved=True
                pause=state/'PAUSA'
                pause.touch()
                self.assertFalse(pilot._admit('XTZ/USDT',9.8,1.001,NOW,tag,'long'))
                pause.unlink()
                with patch('freqtrade.freqtradebot.datetime') as clock:
                    clock.now.return_value=NOW
                    self.assertTrue(engine.execute_entry('XTZ/USDT',10,price=1.001,enter_tag=tag))
                    self.assertFalse(engine.execute_entry('XTZ/USDT',10,price=1.001,enter_tag=tag))
                [trade]=Trade.get_trades_proxy(is_open=True)
                self.assertLessEqual(trade.stake_amount*(1+trade.fee_open),10)
                self.assertIsNotNone(pilot._plan_of(trade))
                pause.touch()
                self.assertEqual(pilot.custom_exit('XTZ/USDT',trade,NOW+timedelta(hours=6),
                                                   1.001,0),'horizonte_intradia')
                self.assertTrue(engine.execute_trade_exit(trade,1.,ExitCheckTuple(ExitType.CUSTOM_EXIT,'prueba')))
                Trade.commit()
                stats=status(state)
                self.assertEqual(len(stats['salidas']),1)
                self.assertGreater(stats['comisiones_usdt'],0)
                self.assertTrue(pilot.book.recent())
                self.assertTrue(runtime.performance(state))
                pause.unlink()
                self.assertFalse(pilot._admit('XTZ/USDT',9.8,1.001,NOW,tag,'long'))
            finally:
                engine.cleanup()
