"""Estrategia Freqtrade de observación y admisión explícita de evidencia."""
from datetime import timedelta
import logging
from math import isfinite
from pathlib import Path

import pandas as pd

from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy, stoploss_from_absolute

from mercado import features
from memoria import Memory
from politica import (
    BUDGET, FEE, MIN_EDGE, ROOT, STAKE, consecutive_pause, expected_edge,
    is_reserved, last_close_stale, load_policy,
)
from transporte import assert_config

logger = logging.getLogger(__name__)
BTC = 'BTC/USDT'
HOUR = timedelta(hours=1)
BAR = timedelta(minutes=15)
GRACE = timedelta(minutes=2)


class PudoskyInteligente(IStrategy):
    INTERFACE_VERSION = 3
    can_short = False
    timeframe = '15m'
    startup_candle_count = 768
    process_only_new_candles = True
    position_adjustment_enable = False
    use_custom_stoploss = True
    use_exit_signal = True
    minimal_roi = {}
    stoploss = -.05
    order_types = {'entry':'limit','exit':'market','stoploss':'market','stoploss_on_exchange':False}

    def __init__(self,config):
        assert_config(config)
        super().__init__(config)
        self.policy = load_policy(ROOT/'aprobacion.json')
        self.journal = Memory(Path(config['user_data_dir'])/'memoria.sqlite')

    def informative_pairs(self):
        return sorted({(p,'1h') for p in self.dp.current_whitelist()}|{(BTC,'1h')})

    def _hora(self,pair):
        frame = self.dp.get_pair_dataframe(pair=pair,timeframe='1h')
        return self._indexed(frame)

    @staticmethod
    def _indexed(frame):
        if frame.empty:
            return pd.DataFrame(columns=['open','high','low','close','volume'],
                                index=pd.DatetimeIndex([],tz='UTC'))
        return frame.set_index('date').sort_index()

    def populate_indicators(self, dataframe, metadata):
        if dataframe.empty:
            return dataframe
        hourly,btc = self._hora(metadata['pair']),self._hora(BTC)
        q = self._indexed(dataframe)
        if hourly.empty or btc.empty:
            result = pd.DataFrame(index=dataframe.index)
        else:
            result = features(hourly,btc,q).reindex(q.index+BAR)
            result.index = dataframe.index
        for key, default in (
            ('breakout',False),('btc_ok',False),('regimen','sin_historial'),('atr_pct',float('nan')),
            ('ruptura_1h',False),('falsa_ruptura_1h',False),('confirmacion_15m',False)):
            values = result.get(key)
            if values is None:
                dataframe[key] = default
            elif key in ('atr_pct','regimen'):
                dataframe[key] = values.ffill()
                if key=='regimen':
                    dataframe[key] = dataframe[key].fillna(default)
            else:
                dataframe[key] = values.eq(True)
        return dataframe

    def populate_entry_trend(self,dataframe,metadata):
        dataframe['enter_long'] = 0
        if self.policy and not dataframe.empty:
            valid = dataframe.breakout & dataframe.btc_ok
            dataframe.loc[valid,['enter_long','enter_tag']] = (1,self.policy.name)
        return dataframe

    def populate_exit_trend(self,dataframe,metadata):
        dataframe['exit_long'] = 0
        return dataframe

    def _recent(self,pair,now):
        frame,_ = self.dp.get_analyzed_dataframe(pair,self.timeframe)
        frame = frame.loc[frame.date+BAR<=now] if 'date' in frame else frame
        return frame.iloc[-1] if not frame.empty else None

    def _reason(self,pair,row,now):
        if row is None:
            return 'sin_datos'
        close = row.date+BAR
        if last_close_stale(close,now,BAR,GRACE):
            return 'vela_15m_atrasada'
        for symbol in {pair,BTC}:
            f = self._hora(symbol)
            f = f.loc[f.index+HOUR<=now]
            if f.empty or last_close_stale(f.index[-1]+HOUR,now,HOUR,GRACE):
                return 'contexto_1h_atrasado'
            if len(f)<72 or not (f.index[-72:].to_series().diff().dropna()==HOUR).all():
                return 'contexto_1h_incompleto'
        if row.regimen=='sin_historial' or not isfinite(row.atr_pct):
            return 'calentamiento'
        if (Path(self.config['user_data_dir'])/'PAUSA').exists():
            return 'pausa_manual'
        if not self.policy:
            return 'sin_estrategia_validada'
        if consecutive_pause(Trade.get_trades_proxy(is_open=False),now):
            return 'pausa_tres_perdidas'
        if not (row.breakout and row.btc_ok):
            return 'patron_o_contexto_insuficiente'
        return 'pendiente_revalidacion'

    def bot_loop_start(self,current_time,**kwargs):
        super().bot_loop_start(current_time,**kwargs)
        stamp = current_time.replace(minute=current_time.minute//15*15,second=0,microsecond=0)
        if self.wallets is not None:
            self.journal.record('saldo',stamp,stamp,None,'cartera_virtual',
                {'disponible_usdt':self.wallets.get_free('USDT'),'total_usdt':self.wallets.get_total('USDT')})
        for pair in self.dp.current_whitelist():
            row = self._recent(pair,current_time)
            reason = self._reason(pair,row,current_time)
            details = {} if row is None else dict(regimen=row.regimen,ruptura_1h=bool(row.ruptura_1h),
                falsa_ruptura_1h=bool(row.falsa_ruptura_1h),compresion_diaria=bool(row.breakout),
                impulso_15m=bool(row.confirmacion_15m),cierre=str(row.date+BAR),
                cierre_precio=float(row.close) if isfinite(row.close) else None)
            details['solapa_fecha_reservada'] = is_reserved(stamp)
            if row is None or reason == 'vela_15m_atrasada':
                self.journal.record('estado',f'{pair}:{stamp}',stamp,pair,reason,details)
            else:
                close = row.date+BAR
                self.journal.record('cierre',f'{pair}:{close}',close,pair,reason,details)

    def custom_stake_amount(self,pair,current_time,current_rate,proposed_stake,min_stake,max_stake,
                            leverage,entry_tag,side,**kwargs):
        if side!='long' or leverage!=1 or not (min_stake or 0)<=STAKE<=max_stake:
            self.journal.record('rechazo',f'{pair}:{current_time:%Y%m%d%H%M}',current_time,pair,'importe_fijo_incompatible')
            return 0.
        return STAKE

    def confirm_trade_entry(self,pair,order_type,amount,rate,time_in_force,current_time,entry_tag,side,**kwargs):
        row = self._recent(pair,current_time)
        reason = self._reason(pair,row,current_time)
        edge = None
        if reason=='pendiente_revalidacion':
            reason = 'senal_cambiada'
            if row.date+BAR==current_time.replace(minute=current_time.minute//15*15,second=0,microsecond=0):
                reason = 'importe_o_lado_incompatible'
                if (entry_tag==self.policy.name and side=='long' and isfinite(rate) and isfinite(amount) and
                    0<rate*amount*(1+FEE)<=BUDGET+1e-9):
                    reason = 'precio_fuera_de_tolerancia'
                    if row.close>0 and abs(rate/row.close-1)<=.005:
                        reason = 'libro_no_verificable'
                        try:
                            book = self.dp.orderbook(pair,1)
                            bid,ask = float(book['bids'][0][0]),float(book['asks'][0][0])
                            depth = float(book['asks'][0][1])
                            if 0<bid<=ask and isfinite(ask) and isfinite(depth) and depth>=amount:
                                spread = (ask-bid)/((ask+bid)/2)
                                edge = expected_edge(self.policy,spread)
                                reason = 'aceptada' if spread<=.003 and edge>=MIN_EDGE else 'beneficio_insuficiente'
                        except (KeyError,IndexError,ValueError,TypeError):
                            pass
                        except Exception as error:
                            # Una consulta fallida no debe autorizar la entrada.
                            logger.warning('Libro DEMO no disponible: %s',type(error).__name__)
        self.journal.record('entrada' if reason=='aceptada' else 'rechazo',
            f'{pair}:{current_time:%Y%m%d%H%M}',current_time,pair,reason,{'ventaja_estres':edge})
        return reason=='aceptada'

    def custom_stoploss(self,pair,trade,current_time,current_rate,current_profit,after_fill,**kwargs):
        if after_fill or current_rate<=0:
            return None
        row = self._recent(pair,current_time)
        if row is None or not isfinite(row.atr_pct) or last_close_stale(row.date+BAR,current_time,BAR,GRACE):
            return None
        distance = min(.05,max(.02,1.5*row.atr_pct))
        return stoploss_from_absolute(trade.open_rate*(1-distance),current_rate,is_short=False,leverage=1.)

    def custom_exit(self,pair,trade,current_time,current_rate,current_profit,**kwargs):
        if current_time-trade.open_date_utc>=timedelta(hours=72):
            return 'salida_72h'
        return None

    def check_entry_timeout(self,pair,trade,order,current_time,**kwargs):
        return (Path(self.config['user_data_dir'])/'PAUSA').exists()

    def order_filled(self,pair,trade,order,current_time,**kwargs):
        self.journal.record('ejecucion',f'{pair}:{order.order_id}',current_time,pair,
            str(order.ft_order_side),dict(id=trade.id,precio=order.safe_price,
            cantidad=order.safe_filled,neto=trade.close_profit_abs,comision_entrada=trade.fee_open_cost,
            comision_salida=trade.fee_close_cost))
