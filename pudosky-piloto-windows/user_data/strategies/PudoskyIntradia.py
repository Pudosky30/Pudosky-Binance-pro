"""Piloto técnico intradía. Las órdenes solo existen en Freqtrade dry-run."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
from math import isfinite
from pathlib import Path

import numpy as np
import pandas as pd
from freqtrade.enums import RunMode
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy, stoploss_from_absolute

from intradia_reglas import (DAILY_LOSS, FEE, MAX_HOLD, MAX_RISK, MAX_SPREAD, MIN_VOLUME, STEP,
                             confirmed, day_of, features, order_plan, pause_reason)
from intradia_runtime import MARKER, check_state, evidence
from memoria import Memory
from panel_piloto import Monitor
from politica import is_reserved
from transporte import assert_config

LOG=logging.getLogger(__name__)
EXPIRY=timedelta(minutes=1)
RESERVE_CAPITAL=90.
TAG='retroceso_intradía'


class PudoskyIntradia(IStrategy):
    INTERFACE_VERSION=3
    can_short=False
    timeframe='5m'
    startup_candle_count=624
    process_only_new_candles=False
    position_adjustment_enable=False
    minimal_roi={}
    use_exit_signal=True
    use_custom_stoploss=True
    stoploss=-MAX_RISK
    trailing_stop=False
    order_types={'entry':'limit','exit':'market','stoploss':'market','stoploss_on_exchange':False}

    def __init__(self,config):
        assert_config(config)
        if (config.get('runmode')!=RunMode.DRY_RUN or config.get('intradia_demo')!=MARKER
            or config.get('max_open_trades')!=1):
            raise RuntimeError('Se requiere la configuración aislada Spot dry-run')
        self.state=Path(config['user_data_dir'])
        check_state(self.state)
        if not (self.state/'PILOTO').is_file() or Path(config['db_url'].removeprefix('sqlite:///')).resolve()!=self.state.resolve()/'freqtrade-demo.sqlite':
            raise RuntimeError('Base de datos fuera del piloto')
        self.amount=float(config['intradia_importe'])
        if not isfinite(self.amount) or not 1<=self.amount<=10:
            raise ValueError('Importe inválido')
        super().__init__(config)
        self.approved=evidence()
        self.book=Memory(self.state/'memoria.sqlite')
        self.monitor=Monitor(self.state)
        self.started=datetime.now(timezone.utc)
        self.connection=None
        self.slot=None
        self.choice=None
        self.cache={}

    @staticmethod
    def analyzed(frame,slot):
        if not {'date','open','high','low','close','volume'}.issubset(frame):
            return None
        candles=frame.loc[frame.date<slot].set_index('date').tail(624)
        expected=pd.date_range(slot-STEP*624,periods=624,freq='5min',tz='UTC')
        if not candles.index.equals(expected):
            # DatetimeIndex puede tener unidades distintas de resolución.
            if len(candles)!=len(expected) or not (candles.index==expected).all():
                return None
        px=candles[['open','high','low','close','volume']]
        if (not np.isfinite(px.to_numpy()).all() or (px<=0).any().any() or
            (px.high<px[['open','close']].max(axis=1)).any() or
            (px.low>px[['open','close']].min(axis=1)).any()):
            return None
        return features(px).iloc[-2:]

    def evaluate(self, now, active):
        slot=pd.Timestamp(now).floor('5min')
        if self.slot!=slot:
            self.cache={}
            self.slot=slot
        self.choice=None
        markets,candidates={},[]
        for pair in active:
            if pair not in self.cache:
                result=self.analyzed(self.dp.get_pair_dataframe(pair,self.timeframe),slot)
                if result is not None:
                    self.cache[pair]=result
            interval=self.cache.get(pair)
            if interval is None:
                markets[pair]={'motivo':'velas_atrasadas_o_contradictorias'}
                continue
            prev,row=interval.iloc[0],interval.iloc[1]
            current={'cierre':slot.isoformat(),'vela':{k:float(row[k]) for k in ('open','high','low','close','volume')},
                     'regimen':'alcista' if row.bull else ('bajista' if row.bear else 'lateral')}
            if prev.signal:
                signal_id=f'{pair}:{prev.name.isoformat()}'
                if not confirmed(prev,row):
                    reason='confirmación cancelada'
                else:
                    plan,reason=order_plan(prev,row.close)
                    if plan and row.quote24>=MIN_VOLUME and now<slot+EXPIRY:
                        candidates.append((-prev.vrel,pair,prev,signal_id))
                        reason='confirmada'
                    elif plan:
                        reason='liquidez_o_plazo_no_vigente'
                self.book.record('confirmacion',signal_id,slot,pair,reason,current)
                current['motivo']=reason
            elif row.signal:
                current.update(motivo='retroceso detectado',confirmar=(slot+STEP).isoformat())
            elif row.quote24<MIN_VOLUME:
                current['motivo']='liquidez 24h insuficiente'
            elif not row.bull:
                current['motivo']='tendencia sin confirmar'
            elif row.pullback:
                current['motivo']='volumen o mecha no confirma'
            else:
                current['motivo']='sin retroceso elegible'
            if row.signal:
                self.book.record('senal',f'{pair}:{row.name.isoformat()}',slot,pair,'retroceso detectado',current)
            markets[pair]=current
        if candidates:
            _,pair,signal,key=min(candidates,key=lambda item:(item[0],item[1]))
            self.choice=(pair,signal,key)
            for _,other,_,other_key in candidates:
                reason=('mejor oportunidad confirmada' if pair==other else 'otra señal tiene mayor volumen relativo')
                if not self.approved and pair==other:
                    reason='confirmada, en observación por evidencia insuficiente'
                markets[other]['motivo']=reason
                self.book.record('ranking',other_key,slot,other,reason,markets[other])
        return markets

    def bot_loop_start(self,current_time,**kwargs):
        active=sorted(set(self.dp.current_whitelist())|{t.pair for t in Trade.get_trades_proxy(is_open=True)})
        markets=self.evaluate(current_time,active)
        state='observación, evidencia pendiente' if not self.approved else 'escaneando'
        if (self.state/'PAUSA').exists():
            state='pausa manual'
        else:
            reason=self._lock_reason(self._closed(),current_time)
            if reason:
                state=reason
        info=dict(estado=state,mercados=markets,inicio=self.started.isoformat(),
                  solapa_reserva_protegida=is_reserved(current_time) or is_reserved(current_time-STEP*624))
        if self.slot is not None:
            self.book.record('escaneo',self.slot,self.slot,None,state,info)
        try:
            self.monitor.update(current_time,self.wallets,Trade.get_trades_proxy(is_open=True),
                                self.dp.orderbook,activity=info)
            status=self.monitor.exchange
            transition=(status.get('ok'),status.get('http'),status.get('error'))
            if status and transition!=self.connection:
                self.book.record('estado_conexion',current_time,current_time,None,
                    'disponible' if status.get('ok') else 'interrumpida',status)
                self.connection=transition
        except Exception:
            LOG.exception('Estado intradía no disponible')

    def populate_indicators(self,dataframe,metadata):
        return dataframe

    def populate_entry_trend(self,dataframe,metadata):
        dataframe['enter_long']=0
        if (self.approved and not dataframe.empty and self.choice and self.choice[0]==metadata['pair'] and
            dataframe.date.iloc[-1]==self.slot-STEP):
            dataframe.loc[dataframe.index[-1],['enter_long','enter_tag']]=(1,TAG)
        return dataframe

    def populate_exit_trend(self,dataframe,metadata):
        dataframe['exit_long']=0
        return dataframe

    def custom_stake_amount(self,pair,current_time,current_rate,proposed_stake,min_stake,max_stake,
                            leverage,entry_tag,side,**kwargs):
        quantity=self.amount/(1+FEE)
        if side=='long' and leverage==1 and (min_stake or 0)<=quantity<=max_stake:
            return quantity
        self.book.record('rechazo',f'{pair}:{self.slot}:presupuesto',current_time,pair,'importe_mínimo_o_saldo')
        return 0.

    @staticmethod
    def _closed():
        return [(t.close_date_utc,float(t.close_profit_abs or 0)) for t in Trade.get_trades_proxy(is_open=False)
                if t.close_date_utc is not None]

    @staticmethod
    def _lock_reason(closed,now):
        ordered=sorted(closed)
        if 100+sum(value for _,value in ordered)<RESERVE_CAPITAL:
            return 'reserva_capital_90_usdt'
        reason=pause_reason(ordered,now)
        if reason:
            return reason
        if (len(ordered)>=3 and day_of(ordered[-1][0])==day_of(now)
            and all(value<0 for _,value in ordered[-3:])):
            return 'tres_perdidas_consecutivas'
        return None

    def confirm_trade_entry(self,pair,order_type,amount,rate,time_in_force,current_time,entry_tag,side,**kwargs):
        try:
            return self._admit(pair,amount,rate,current_time,entry_tag,side)
        except Exception:
            LOG.exception('Entrada bloqueada al verificar condiciones')
            return False

    def _admit(self,pair,amount,rate,now,tag,side):
        if not self.approved or not self.choice or self.slot is None or self.choice[0]!=pair:
            return False
        _,signal,key=self.choice
        plan=None
        if side!='long' or tag!=TAG or not isfinite(amount) or not isfinite(rate):
            reason='entrada_invalida'
        elif not self.slot<=now<self.slot+EXPIRY:
            reason='confirmacion_vencida'
        elif (self.state/'PAUSA').exists():
            reason='pausa_manual'
        elif not 0<amount*rate*(1+FEE)<=self.amount+1e-9 or self.wallets.get_free('USDT')<amount*rate*(1+FEE):
            reason='importe_o_capital'
        elif Trade.get_trades_proxy(is_open=True):
            reason='exposicion_maxima'
        else:
            closed=self._closed()
            reason=self._lock_reason(closed,now)
            if not reason:
                quote=self.dp.orderbook(pair,1)
                bid=float(quote['bids'][0][0])
                ask, depth=(float(v) for v in quote['asks'][0][:2])
                if (not all(isfinite(v) for v in (bid,ask,depth)) or
                    not 0<bid<=ask<=rate or (ask-bid)/ask>MAX_SPREAD or depth<amount):
                    reason='libro_o_spread_no_admisible'
                else:
                    plan,reason=order_plan(signal,rate)
                    losses=-sum(min(0,v) for stamp,v in closed if day_of(stamp)==day_of(now))
                    risk=self.amount*plan.loss_fraction if plan else 0
                    if plan and losses+risk>DAILY_LOSS:
                        plan,reason=None,'riesgo_diario_proyectado'
                    elif plan and self.wallets.get_free('USDT')-risk<RESERVE_CAPITAL:
                        plan,reason=None,'riesgo_reserva_proyectado'
        if not plan:
            self.book.record('rechazo',f'{key}:{reason}',now,pair,reason)
            return False
        # Una transacción duradera reserva cada señal antes del envío a la cartera virtual.
        with closing(self.book.connect()) as db,db:
            cur=db.execute("INSERT OR IGNORE INTO registro VALUES ('plan',?,?,?,?,?)",
              (key,now.isoformat(),pair,'admitida',json.dumps(dict(plan._asdict(),referencia=rate))))
            return cur.rowcount==1

    def _plan_of(self,trade):
        value=trade.get_custom_data('intradia_plan')
        if value:
            return value
        with closing(self.book.connect()) as db:
            row=db.execute("SELECT datos FROM registro WHERE categoria='plan' AND mercado=? AND momento<=? "
                "ORDER BY momento DESC LIMIT 1",(trade.pair,trade.open_date_utc.isoformat())).fetchone()
        return json.loads(row[0]) if row else None

    def custom_stoploss(self,pair,trade,current_time,current_rate,current_profit,after_fill,**kwargs):
        plan=self._plan_of(trade)
        if plan:
            return stoploss_from_absolute(max(plan['stop'],trade.open_rate*(1-MAX_RISK)), current_rate)

    def custom_exit(self,pair,trade,current_time,current_rate,current_profit,**kwargs):
        plan=self._plan_of(trade)
        if not plan:
            return 'plan_no_recuperado'
        if current_rate<=max(plan['stop'],trade.open_rate*(1-MAX_RISK)):
            return 'stop_estructura'
        if current_rate>=plan['objective']:
            return 'objetivo_2r_netos'
        if current_time-trade.open_date_utc>=MAX_HOLD:
            return 'horizonte_intradia'
        frame=self.cache.get(pair)
        if frame is not None and not frame.iloc[-1].bull:
            return 'tendencia_invalidada'

    def check_entry_timeout(self,pair,trade,order,current_time,**kwargs):
        return (self.state/'PAUSA').exists() or current_time-trade.open_date_utc>=EXPIRY

    def order_filled(self,pair,trade,order,current_time,**kwargs):
        if order.ft_order_side==trade.entry_side:
            plan=self._plan_of(trade)
            if plan:
                trade.set_custom_data('intradia_plan',plan)
        fees=lambda side:getattr(trade,f'fee_{side}_cost')
        self.book.record('ejecucion',f'{pair}:{order.order_id}',current_time,pair,str(order.ft_order_side),
             {'id':trade.id,'precio':order.safe_price,'cantidad':order.safe_filled,
              'neto':trade.close_profit_abs,'comision_entrada':fees('open'),'comision_salida':fees('close')})
