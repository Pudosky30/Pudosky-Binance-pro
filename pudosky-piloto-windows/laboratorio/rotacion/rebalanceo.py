"""Ordena dos ejecuciones en la apertura de un rebalanceo histórico Spot."""
from freqtrade.enums import RunMode, TradingMode
from freqtrade.optimize.backtesting import (
    Backtesting, OPEN_IDX, HIGH_IDX, LOW_IDX, CLOSE_IDX, LONG_IDX, ELONG_IDX,
)
from freqtrade.persistence import LocalTrade
from freqtrade.exchange import price_to_precision


class RebalanceoHistorico(Backtesting):
    def __init__(self,config,*args,**kwargs):
        if (config.get('runmode')!=RunMode.BACKTEST or config.get('dry_run') is not True or
            config.get('trading_mode')!=TradingMode.SPOT or config.get('max_open_trades')!=1):
            raise ValueError('Rebalanceo exclusivo de backtest Spot de una posición')
        super().__init__(config,*args,**kwargs)

    def check_for_trade_entry(self,row):
        if row[LONG_IDX]==1 and row[ELONG_IDX]==1:
            return 'long'
        return super().check_for_trade_entry(row)

    def backtest_loop(self,row,pair,current_time,trade_dir,can_enter):
        if row[LONG_IDX]!=1 and row[ELONG_IDX]!=1:
            return super().backtest_loop(row,pair,current_time,trade_dir,can_enter)
        at_open = list(row)
        precision, mode = self.get_pair_precision(pair,current_time)
        opening_tick = price_to_precision(row[OPEN_IDX],precision,mode)
        for i in (OPEN_IDX,HIGH_IDX,LOW_IDX,CLOSE_IDX):
            at_open[i] = opening_tick
        if row[LONG_IDX]!=1 or row[ELONG_IDX]!=1:
            return super().backtest_loop(tuple(at_open),pair,current_time,trade_dir,can_enter)
        at_open[LONG_IDX] = 0
        super().backtest_loop(tuple(at_open),pair,current_time,None,False)
        # No reservar saldo ni comprar si la posición anterior no quedó liquidada.
        if LocalTrade.bt_open_open_trade_count or not can_enter:
            return None
        at_open[LONG_IDX],at_open[ELONG_IDX] = 1,0
        return super().backtest_loop(tuple(at_open),pair,current_time,trade_dir,True)
