"""Validación externa semanal sobre cuatro pares nuevos para PUDOSKY."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ciclos_descarga import BAR, BEGIN, END, SYMBOLS, chunks, millis
from investigar import COSTS, HERE, Memory, dd, holm, passive, sha, write_csv

UNIVERSE = SYMBOLS[1:]
START = '2020-01-01'
RULES = ('original','momentum_efectivo')
ANCHOR = pd.Timestamp('2020-01-06',tz='UTC')


def load_external(root):
    meta = json.loads((root/'manifiesto.json').read_bytes())
    idx = {(r['symbol'],r['start'],r['end']):r for r in meta}
    if len(meta)!=len(idx) or set(idx)!=set(chunks()):
        raise ValueError('Manifiesto incongruente')
    assets = defaultdict(list)
    for s,a,b in chunks():
        raw = gzip.decompress((root/s/f'{a}.json.gz').read_bytes())
        if sha(raw)!=idx[s,a,b]['sha256']:
            raise ValueError(f'Huella inválida: {s} {a}')
        x = np.array([row[:9] for row in json.loads(raw)],float)
        if (not np.array_equal(x[:,0],np.arange(a,b,BAR)) or
            not np.array_equal(x[:,6],x[:,0]+BAR-1) or not np.isfinite(x).all() or
            np.any(x[:,3]<=0) or np.any(x[:,2]<np.maximum(x[:,1],x[:,4])) or
            np.any(x[:,3]>np.minimum(x[:,1],x[:,4])) or np.any(x[:,[5,7,8]]<0)):
            raise ValueError(f'OHLCV inválido: {s} {a}')
        f = pd.DataFrame(x[:,[1,2,3,4,5,7]],columns=['open','high','low','close','volume','quote'],
            index=pd.to_datetime(x[:,0].astype('int64'),unit='ms',utc=True))
        assets[s[:-4]].append(f)
    return {s:pd.concat(assets[s]) for s in SYMBOLS}


def features(data):
    c = pd.DataFrame({s:data[s].close for s in SYMBOLS})
    r28 = c.pct_change(28,fill_method=None).shift()
    r7 = c.pct_change(7,fill_method=None).shift()
    btc_ok = c.BTC.shift()>c.BTC.rolling(30).mean().shift()
    btc90 = c.BTC.pct_change(90,fill_method=None).shift()
    regime = pd.Series(np.select(
        [btc90>.15,btc90<-.15,btc90.notna()],['alcista','bajista','lateral'],default='sin_historial'),
        index=c.index)
    return r28,r7,btc_ok,regime


def plans_for(rule, grid, features, db):
    r28,r7,btc_ok,_ = features
    plans = []
    for i in np.flatnonzero((grid-ANCHOR).days%7==0):
        t = grid[i]
        eligible = r28.loc[t,UNIVERSE].dropna()
        selected = eligible.idxmax() if len(eligible)==len(UNIVERSE) else None
        if i+7>=len(grid):
            reason = 'horizonte_fuera_del_bloque'
        elif not btc_ok.at[t]:
            reason = 'BTC_bajo_SMA30'
        elif selected is None or eligible[selected]<=0:
            reason = 'sin_fuerza_positiva'
        elif rule=='momentum_efectivo' and not (r7.at[t,selected]>0 and r28.at[t,'BTC']>0):
            reason = 'efectivo_por_momentum'
        else:
            reason = 'comprar'
            plans.append((i,i+7,selected))
        db.record('ciclos_decision',f'{rule}:{t}',t,selected,reason,{'regla':rule})
    return plans


def simulate(opening,grid,plans,cost):
    commission,half_spread,slippage = cost
    half_spread /= 2
    fr = half_spread+slippage
    nav = np.zeros(len(grid))
    exposed = np.zeros(len(grid),dtype=bool)
    tape = []
    for i,j,s in plans:
        x = opening[s]
        buy,sell = x[i]*(1+fr),x[j]*(1-fr)
        q = 10/(buy*(1+commission))
        net = q*sell*(1-commission)-10
        nav[i:j] += q*x[i:j]*(1-fr)*(1-commission)-10
        nav[j:] += net
        exposed[i:j] = True
        tape.append(dict(mercado=s,entrada=str(grid[i].date()),salida=str(grid[j].date()),
                         bruto=float(q*(x[j]-x[i])),neto=float(net),
                         comisiones=float(q*(buy+sell)*commission),
                         spread=float(q*(x[i]+x[j])*half_spread),
                         deslizamiento=float(q*(x[i]+x[j])*slippage)))
    return nav,exposed,tape


def bootstrap(values,block):
    rng = np.random.default_rng(20261208+block)
    n = len(values)
    starts = rng.integers(0,n,size=(9999,(n+block-1)//block))
    indices = ((starts[:,:,None]+np.arange(block))%n).reshape(len(starts),-1)[:,:n]
    average = values.mean()
    return float((1+np.sum((values[indices]-average).mean(axis=1)>=average-1e-14))/(len(starts)+1))


def summarize(nav, hold, tape, exposed, grid):
    p = np.array([t['neto'] for t in tape])
    wins,loses = p[p>1e-10],p[p<-1e-10]
    daily = pd.Series(np.diff(np.r_[0.,nav]),index=grid)
    ref = pd.Series(np.diff(np.r_[0.,hold]),index=grid)
    monthly = daily.resample('MS').sum()
    m_hold = ref.resample('MS').sum()
    stats = dict(operaciones=len(p),ganancias=len(wins),perdidas=len(loses),
        neto=float(nav[-1]),neto_oper=float(nav[-1]/len(p)) if len(p) else None,
        pf=float(wins.sum()/-loses.sum()) if len(loses) else None,
        drawdown=dd(nav),drawdown_mantener=dd(hold),mantener=float(hold[-1]),efectivo=0.,
        dias_expuesto=int(exposed.sum()),peor_mes=float(monthly.min()),peor_mes_mantener=float(m_hold.min()),
        desv_mensual=float(monthly.std()),desv_mensual_mantener=float(m_hold.std()),
        meses_positivos=int((monthly>1e-9).sum()),meses_negativos=int((monthly<-1e-9).sum()),
        meses_planos=int((monthly.abs()<=1e-9).sum()),
        **{k:sum(t[k] for t in tape) for k in ('bruto','comisiones','spread','deslizamiento')})
    stats['p'] = max(bootstrap(z.to_numpy(),k) for k in (3,6) for z in (monthly,monthly-m_hold))
    return stats,daily,ref,monthly,m_hold


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--datos',type=Path,required=True)
    cli.add_argument('--salida',type=Path,required=True)
    cli.add_argument('--mercados',type=Path)
    a = cli.parse_args()
    a.salida.mkdir(parents=True,exist_ok=True)
    before = {name:sha((HERE/name).read_bytes()) for name in
              ('protocolo-ciclos.md','ciclos_estudio.py','ciclos_descarga.py','rebalanceo.py')}
    (a.salida/'sello.json').write_text(json.dumps(before,indent=2)+'\n')
    data = load_external(a.datos)
    grid = pd.date_range(START,END,inclusive='left',freq='1D',tz='UTC')
    info = features(data)
    opening = {s:data[s].open.reindex(grid).to_numpy() for s in UNIVERSE}
    regime = info[-1].reindex(grid)
    plans, stats = {},{}
    monthly_rows,yearly_rows,regime_rows,trades = [],[],[],[]
    db = Memory(a.salida/'memoria-laboratorio.sqlite')
    for rule in RULES:
        orders = plans_for(rule,grid,info,db)
        plans[rule] = [dict(entrada=str(grid[i].date()),salida=str(grid[j].date()),activo=s) for i,j,s in orders]
        for label,cost in COSTS.items():
            nav,exposed,t = simulate(opening,grid,orders,cost)
            hold = passive(opening,UNIVERSE,cost)
            x,daily,ref,monthly,m_hold = summarize(nav,hold,t,exposed,grid)
            stats[rule,label] = dict(regla=rule,escenario=label,**x)
            for time in monthly.index:
                monthly_rows.append(dict(regla=rule,escenario=label,mes=str(time.date()),
                    neto=float(monthly.at[time]),mantener=float(m_hold.at[time])))
            for year in sorted(set(grid.year)):
                mask = grid.year==year
                yearly_rows.append(dict(regla=rule,escenario=label,anio=year,
                    dias_expuesto=int(exposed[mask].sum()),neto=float(daily[mask].sum()),
                    mantener=float(ref[mask].sum())))
            for r in ('alcista','bajista','lateral'):
                mask = regime==r
                regime_rows.append(dict(regla=rule,escenario=label,regimen=r,dias=int(mask.sum()),
                    dias_expuesto=int(exposed[mask.to_numpy()].sum()),neto=float(daily[mask].sum()),
                    mantener=float(ref[mask].sum())))
            trades.extend(dict(regla=rule,escenario=label,**row) for row in t)
    for rule,p in zip(RULES,holm([stats[r,'estres']['p'] for r in RULES])):
        b,s = (stats[rule,label] for label in COSTS)
        qualifies = (s['operaciones']>=200 and (b['pf'] or 0)>1.3 and b['neto']>0 and
                     s['neto']>max(0,s['mantener']) and (s['neto_oper'] or 0)>=.02 and p<=.05)
        for label,x in (('base',b),('estres',s)):
            x.update(p_holm=float(p),criterios_preliminares=bool(qualifies))
            db.record('ciclos_resumen',f'{rule}:{label}',grid[-1],None,label,x)
    for name,rows in [('resumen',list(stats.values())),('mensual',monthly_rows),('anual',yearly_rows),
                      ('regimenes',regime_rows),('operaciones',trades)]:
        write_csv(a.salida/f'{name}.csv',rows)
    (a.salida/'planes.json').write_text(json.dumps(plans,indent=2)+'\n')
    if a.mercados:
        from ejecutar_freqtrade import run
        market = json.loads(a.mercados.read_bytes())
        run({s:data[s] for s in UNIVERSE},plans,market,a.salida,START,END)


if __name__=='__main__':
    main()
