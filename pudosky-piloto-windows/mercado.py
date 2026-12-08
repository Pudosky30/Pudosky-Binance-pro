"""Características causales con ventanas expresadas en horas."""
import numpy as np
import pandas as pd


def daily_features(hourly):
    cols = {'open':'first','high':'max','low':'min','close':'last','volume':'sum'}
    if hourly.empty:
        return pd.DataFrame(columns=[*cols,'atr','sma30','breakout'])
    grouped = hourly.resample('1D', closed='left', label='right')
    d = grouped.agg(cols)
    d = d.loc[grouped.close.count()==24].copy()
    # Conservar los días faltantes en las ventanas para impedir calentamiento por saltos.
    d = d.asfreq('1D')
    previous = d.close.shift()
    tr = pd.concat([d.high-d.low,(d.high-previous).abs(),(d.low-previous).abs()],axis=1).max(axis=1)
    atr5, atr20 = tr.rolling(5).mean(), tr.rolling(20).mean()
    level = d.high.shift().rolling(20).max()
    d['breakout'] = ((d.close>level) & (previous<=level) & (atr5.shift()<atr20.shift()))
    d['sma30'] = d.close.rolling(30).mean()
    d['atr'] = atr20
    return d


def features(hourly, btc, quarter):
    d = daily_features(hourly)
    b = daily_features(btc)
    # La hora de apertura t equivale al cierre de la vela iniciada en t-1h.
    t = hourly.index+pd.Timedelta(hours=1)
    f = pd.DataFrame(index=t)
    f['breakout'] = d.breakout.reindex(t,fill_value=False).astype(bool)
    f['btc_ok'] = (b.close>b.sma30).reindex(t,method='ffill').eq(True)
    four = hourly.resample('4h',closed='left',label='right').agg(
        {'close':'last','high':'max','low':'min'})
    counts = hourly.close.resample('4h',closed='left',label='right').count()
    four.loc[counts!=4,['close','high','low']] = np.nan
    delta = four.close.ewm(span=6, min_periods=6).mean()/four.close.ewm(span=18,min_periods=18).mean()-1
    rate = delta.reindex(t,method='ffill')
    f['regimen'] = np.select([rate>.005,rate<-.005,rate.notna()],
                             ['alcista','bajista','lateral'], default='sin_historial')
    f['atr_pct'] = (d.atr/d.close).reindex(t,method='ffill')
    ceiling = hourly.high.shift().rolling(20).max()
    floor = hourly.low.shift().rolling(20).min()
    f['ruptura_1h'] = (hourly.close>ceiling).to_numpy()
    f['falsa_ruptura_1h'] = ((hourly.low<floor)&(hourly.close>floor)).to_numpy()
    lower = quarter.close.copy()
    lower.index += pd.Timedelta(minutes=15)
    f['confirmacion_15m'] = (lower>lower.shift()).reindex(t).fillna(False)
    return f
