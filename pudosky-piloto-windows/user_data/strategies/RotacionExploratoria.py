"""Ejecución exploratoria, aislada de la política de estrategias aprobadas."""
from datetime import timedelta
from math import isfinite
import logging
from pathlib import Path

import pandas as pd
from freqtrade.enums import RunMode
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy

from diagnostico_piloto import WINDOW, lunes
from exploracion_rotacion import ASSETS, MARK, check_state
from memoria import Memory
from panel_piloto import Monitor
from politica import FEE, is_reserved
from rotacion_congelada import elegir
from transporte import assert_config

BAR=timedelta(minutes=5)
TAG='rotacion_congelada'
BTC='BTC'
logger=logging.getLogger(__name__)


def auditar_cierres(data, decision):
    want=pd.date_range(decision-timedelta(days=30),periods=30,freq='1D',tz='UTC')
    series={}
    missing=[]
    for s in (BTC,*ASSETS):
        d=data[s]
        if 'date' not in d or 'close' not in d or d.date.duplicated().any():
            missing.append(s)
            continue
        close=d.set_index('date').close.reindex(want)
        if len(close)!=30 or not all(isfinite(x) and x>0 for x in close):
            missing.append(s)
            continue
        series[s]=close
    if missing:
        details={s+'/USDT':dict(motivo='velas_no_verificadas' if s in missing else 'contexto_incompleto',
                                series_invalidas=missing) for s in ASSETS}
        return None,'velas_no_verificadas',details
    p=pd.DataFrame(series)
    r28=p.iloc[-1]/p.iloc[-29]-1
    r7=p.iloc[-1]/p.iloc[-8]-1
    btc_trend=bool(p.BTC.iloc[-1]>p.BTC.mean())
    selected,why=elegir(ASSETS,r28,r7,btc_trend,r28.BTC)
    leader=max(ASSETS,key=lambda s:r28[s])
    details={}
    for s in ASSETS:
        if why=='BTC_bajo_SMA30':
            reason=why
        elif s!=leader:
            reason='no_es_lider_28d'
        elif why=='efectivo_por_momentum':
            failed=[]
            if r7[s]<=0:
                failed.append('lider_7d_no_positivo')
            if r28.BTC<=0:
                failed.append('BTC_28d_no_positivo')
            reason=' / '.join(failed)
        else:
            reason='lider_seleccionado' if selected else why
        details[s+'/USDT']=dict(motivo=reason,retorno_28d=float(r28[s]),retorno_7d=float(r7[s]),
                                lider_28d=leader,btc_28d=float(r28.BTC),btc_sobre_sma30=btc_trend)
    return selected,why,details


def closed_prices(data, decision):
    selected,why,_=auditar_cierres(data,decision)
    return selected,why


class RotacionExploratoria(IStrategy):
    INTERFACE_VERSION=3
    can_short=False
    timeframe='5m'
    startup_candle_count=32
    process_only_new_candles=False
    position_adjustment_enable=False
    use_exit_signal=True
    minimal_roi={}
    stoploss=-.99
    order_types={'entry':'limit','exit':'market','stoploss':'market','stoploss_on_exchange':False}

    def __init__(self,config):
        assert_config(config)
        if (config.get('runmode')!=RunMode.DRY_RUN or config.get('rotacion_exploratoria')!=MARK or
            config.get('max_open_trades')!=1 or
            config['exchange']['pair_whitelist']!=[s+'/USDT' for s in ASSETS]):
            raise RuntimeError('Solo piloto dry-run aislado')
        self.state=Path(config['user_data_dir'])
        check_state(self.state)
        if not (self.state/'PILOTO').is_file() or Path(config['db_url'].removeprefix('sqlite:///')).resolve()!=self.state.resolve()/'freqtrade-demo.sqlite':
            raise RuntimeError('Base de datos fuera del piloto')
        super().__init__(config)
        self.journal=Memory(self.state/'memoria.sqlite')
        self.monitor=Monitor(self.state)
        self.now=None
        self.selected=None

    def informative_pairs(self):
        return [(s+'/USDT','1d') for s in (BTC,*ASSETS)]

    def bot_loop_start(self,current_time,**kwargs):
        self.now=current_time
        self.selected=None
        stamp=current_time.replace(minute=current_time.minute//5*5,second=0,microsecond=0)
        if self.wallets is not None:
            self.journal.record('saldo',stamp,stamp,None,'cartera_virtual',
                {'disponible_usdt':self.wallets.get_free('USDT'),'total_usdt':self.wallets.get_total('USDT')})
        self._mostrar_estado(current_time)
        week=lunes(current_time)
        if not week<=current_time<week+WINDOW:
            if current_time.weekday()==0:
                self.journal.record('estado_piloto',str(week),current_time,None,'fuera_de_ventana')
            return
        if (self.state/'PAUSA').exists():
            result='pausa_manual'
            details={s+'/USDT':{'motivo':result} for s in ASSETS}
        else:
            frames={s:self.dp.get_pair_dataframe(pair=s+'/USDT',timeframe='1d') for s in (BTC,*ASSETS)}
            self.selected,result,details=auditar_cierres(frames,week)
        self.journal.record('decision_piloto',f'{week}:{result}',current_time,self.selected,result,
            {'semana':week.isoformat(),'solapa_fecha_reservada':is_reserved(week),
             'solo_tecnico':True,'por_mercado':details})

    def populate_indicators(self,dataframe,metadata):
        return dataframe

    def _mostrar_estado(self,current_time):
        try:
            self.monitor.update(current_time,self.wallets,Trade.get_trades_proxy(is_open=True),self.dp.orderbook)
        except Exception:
            logger.exception('No se pudo actualizar el panel informativo')


    def populate_entry_trend(self,dataframe,metadata):
        dataframe['enter_long']=0
        if (not dataframe.empty and self.now and self.selected and metadata['pair']==self.selected+'/USDT' and
            self.now<lunes(self.now)+WINDOW and timedelta(0)<=self.now-(dataframe.date.iloc[-1]+BAR)<=BAR+timedelta(minutes=1)):
            dataframe.loc[dataframe.index[-1],['enter_long','enter_tag']]=(1,TAG)
        return dataframe

    def populate_exit_trend(self,dataframe,metadata):
        dataframe['exit_long']=0
        return dataframe

    def custom_stake_amount(self,pair,current_time,current_rate,proposed_stake,min_stake,max_stake,
                            leverage,entry_tag,side,**kwargs):
        amount=10/(1+FEE)
        return amount if side=='long' and leverage==1 and (min_stake or 0)<=amount<=max_stake else 0.

    def confirm_trade_entry(self,pair,order_type,amount,rate,time_in_force,current_time,entry_tag,side,**kwargs):
        try:
            return self._confirm(pair,amount,rate,current_time,entry_tag,side)
        except Exception:
            logger.exception('Piloto: entrada bloqueada por fallo en la verificación')
            return False

    def _confirm(self,pair,amount,rate,current_time,entry_tag,side):
        week=lunes(current_time)
        reason='aceptada'
        if (self.now is None or lunes(self.now)!=week or current_time>=week+WINDOW or
            not self.selected or pair!=self.selected+'/USDT' or entry_tag!=TAG or side!='long'):
            reason='senal_fuera_de_ventana'
        elif (self.state/'PAUSA').exists():
            reason='pausa_manual'
        elif not isfinite(amount) or not isfinite(rate) or not 0<amount*rate*(1+FEE)<=10+1e-9:
            reason='importe_fuera_de_limite'
        elif Trade.get_trades_proxy(is_open=True):
            reason='liquidacion_pendiente'
        elif any(t.open_date_utc>=week for t in Trade.get_trades_proxy(open_date=week-timedelta(seconds=1))):
            reason='ciclo_ya_registrado'
        self.journal.record('entrada_piloto',f'{week}:{pair}:{reason}',current_time,pair,reason,
            {'referencia':rate if isfinite(rate) else None,'segundos_desde_rebalanceo':(current_time-week).total_seconds()})
        return reason=='aceptada'

    def custom_exit(self,pair,trade,current_time,current_rate,current_profit,**kwargs):
        if lunes(current_time)>lunes(trade.open_date_utc):
            return 'rebalanceo_semanal'

    def check_entry_timeout(self,pair,trade,order,current_time,**kwargs):
        return current_time>=lunes(trade.open_date_utc)+WINDOW or (self.state/'PAUSA').exists()

    def order_filled(self,pair,trade,order,current_time,**kwargs):
        self.journal.record('ejecucion',f'{pair}:{order.order_id}',current_time,pair,str(order.ft_order_side),
            {'id':trade.id,'precio':order.safe_price,'cantidad':order.safe_filled,
             'neto':trade.close_profit_abs,'comision_entrada':trade.fee_open_cost,
             'comision_salida':trade.fee_close_cost,'solo_tecnico':True})
