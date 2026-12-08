"""Reproducción de planes cerrados. Freqtrade no puede cargarla en modo de trading."""
from datetime import timedelta

from freqtrade.enums import RunMode
from freqtrade.strategy import IStrategy


class SoloHistorico(IStrategy):
    INTERFACE_VERSION = 3
    can_short = False
    timeframe = '1d'
    minimal_roi = {}
    stoploss = -.99
    use_exit_signal = True
    position_adjustment_enable = False

    def __init__(self,config):
        if config.get('runmode')!=RunMode.BACKTEST or config.get('dry_run') is not True:
            raise RuntimeError('Este adaptador solo admite backtesting offline')
        super().__init__(config)

    def populate_indicators(self,dataframe,metadata):
        return dataframe

    def populate_entry_trend(self,dataframe,metadata):
        pair = metadata['pair'].split('/')[0]
        points = {p['entrada'] for p in self.config['rotacion_plan'] if p['activo']==pair}
        dates = (dataframe.date+timedelta(days=1)).dt.strftime('%Y-%m-%d')
        dataframe['enter_long'] = dates.isin(points).astype(int)
        return dataframe

    def populate_exit_trend(self,dataframe,metadata):
        pair = metadata['pair'].split('/')[0]
        points = {p['salida'] for p in self.config['rotacion_plan'] if p['activo']==pair}
        dates = (dataframe.date+timedelta(days=1)).dt.strftime('%Y-%m-%d')
        dataframe['exit_long'] = dates.isin(points).astype(int)
        return dataframe
