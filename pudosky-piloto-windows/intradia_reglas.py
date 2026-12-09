"""Reglas congeladas del laboratorio intradía, compartidas con Freqtrade."""
from datetime import timedelta, timezone
from math import isfinite
from typing import NamedTuple

import pandas as pd

STEP = timedelta(minutes=5)
MAX_HOLD = timedelta(hours=6)
BOGOTA = timezone(timedelta(hours=-5))
DAILY_LOSS = 2.
FEE = .001
BASE_FRICTION = .0006
MAX_SPREAD = .0012
MAX_RISK = .03
MIN_VOLUME = 10_000_000


class Plan(NamedTuple):
    stop: float
    objective: float
    loss_fraction: float
    net_rr: float


def features(frame):
    """El índice de origen señala la apertura de cada vela de cinco minutos."""
    x = frame.copy().sort_index()
    hist = x.resample('1h').agg({'close':'last','volume':'min'})
    hist.loc[(x.close.resample('1h').count()!=12)|(hist.volume<=0),'close'] = float('nan')
    c = hist.close
    e20, e50 = c.ewm(span=20,adjust=False,min_periods=20).mean(), c.ewm(span=50,adjust=False,min_periods=50).mean()
    valid = c.rolling(50).count()==50
    hist['bull'] = valid&(c>e20)&(e20>e50)
    hist['bear'] = valid&(c<e20)&(e20<e50)
    hist.index += timedelta(hours=1)
    closing=x.index+STEP
    for field in ('bull','bear'):
        x[field]=hist[field].reindex(closing,method='ffill').fillna(False).to_numpy()
    prev=x.close.shift()
    ref=x.close.ewm(span=20,adjust=False,min_periods=20).mean().shift()
    tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x['atr']=tr.rolling(14).mean()
    x['resistance']=x.high.shift().rolling(288).max()
    x['vrel']=x.volume/x.volume.shift().rolling(20).mean()
    x['quote24']=x.get('quote',x.volume*x.close).rolling(288).sum()
    body=x.close-x.open
    x['pullback']=(prev>ref)&(x.low<=ref)&(x.close>ref)&(body>0)
    x['wick_ok']=(x.high-x.close)<=body
    x['signal']=x.bull&x.pullback&x.wick_ok&(x.vrel>=1.1)&(x.quote24>=MIN_VOLUME)
    return x


def order_plan(signal, entry, fee=FEE, friction=BASE_FRICTION):
    atr, low, ceiling, reference = (float(signal[k]) for k in ('atr','low','resistance','close'))
    if not all(isfinite(v) and v>0 for v in (entry,atr,low,ceiling,reference)):
        return None,'precios_incompletos'
    if abs(entry-reference)>.4*atr:
        return None,'precio_desplazado'
    stop=min(low-.15*atr,entry-.6*atr)
    distance=entry-stop
    if stop<=0 or distance>min(2.5*atr,MAX_RISK*entry):
        return None,'stop_demasiado_lejano'
    paid=entry*(1+fee)*(1+friction)
    sell_factor=(1-fee)*(1-friction)
    loss=paid-stop*sell_factor
    target=(paid+2*loss)/sell_factor
    if target>ceiling:
        return None,'resistencia_antes_del_objetivo'
    return Plan(stop,target,loss/paid,(target*sell_factor-paid)/loss),'apta'


def confirmed(signal, check):
    return bool(check['bull'] and check['close']>=signal['close'] and check['close']>check['open']
                and check['volume']>0)


def day_of(when):
    return when.astimezone(BOGOTA).date()


def pause_reason(closed, now):
    pnl=[value for stamp,value in sorted(closed) if day_of(stamp)==day_of(now)]
    if sum(x for x in pnl if x<0)<=-DAILY_LOSS:
        return 'limite_perdida_diaria'
    if len(pnl)>=3 and all(x<0 for x in pnl[-3:]):
        return 'tres_perdidas_consecutivas'
    return None
