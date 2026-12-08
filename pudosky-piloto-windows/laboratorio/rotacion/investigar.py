"""Laboratorio de rotación offline. El sello de desarrollo precede al bloque final."""
import argparse
import csv
import gzip
import hashlib
from itertools import product
import json
from math import comb
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT))
from memoria import Memory
from descarga import BAR, BEGIN, END, SYMBOLS, chunks, millis

DEV = '2020-12-01','2022-01-01'
FINAL = '2022-01-01',END
RULES = ['original','ampliada','sin_btc','momentum','proteccion','filtros','retener']
PERIODS = [1,3,7]
COSTS = {'base':(.001,.0006,.0003),'estres':(.002,.0012,.0008)}
ANCHOR = pd.Timestamp('2020-09-07',tz='UTC')
EXP = 10.
CAP = 100.


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(root, end):
    meta = json.loads((root/'manifiesto.json').read_bytes())
    idx = {(r['symbol'],r['start']):r for r in meta}
    assets = {}
    until = millis(end)
    for s,a,b in chunks():
        raw = gzip.decompress((root/s/f'{a}.json.gz').read_bytes())
        if sha(raw)!=idx[s,a]['sha256']:
            raise ValueError(f'Huella incompatible: {s}')
        x = np.array([r[:9] for r in json.loads(raw)],float)
        x = x[x[:,0]<until]
        if (not np.array_equal(x[:,0],np.arange(a,min(b,until),BAR)) or
            not np.array_equal(x[:,6],x[:,0]+BAR-1) or not np.isfinite(x).all() or
            np.any(x[:,3]<=0) or np.any(x[:,2]<np.maximum(x[:,1],x[:,4])) or
            np.any(x[:,3]>np.minimum(x[:,1],x[:,4])) or np.any(x[:,[5,7,8]]<0)):
            raise ValueError(f'Datos inválidos: {s}')
        assets[s[:-4]] = pd.DataFrame(x[:,[1,2,3,4,5,7]],
            columns=['open','high','low','close','volume','quote'],
            index=pd.to_datetime(x[:,0].astype('int64'),unit='ms',utc=True))
    if set(assets)!=set(SYMBOLS):
        raise ValueError('Universo incompleto')
    return assets


def features(data):
    c = pd.DataFrame({s:x.close for s,x in data.items()})
    q = pd.DataFrame({s:x.quote for s,x in data.items()})
    prev = c.shift()
    r28 = c.pct_change(28,fill_method=None).shift()
    r7 = c.pct_change(7,fill_method=None).shift()
    above30 = prev>c.rolling(30).mean().shift()
    above90 = prev.BTC>c.BTC.rolling(90).mean().shift()
    below90 = prev.BTC<c.BTC.rolling(90).mean().shift()
    liquid = q.rolling(28).median().shift()>=10_000_000
    vol = c.pct_change(fill_method=None).rolling(28).std().shift()
    return r28,r7,above30,above90,below90,liquid,vol


def selections(info, rules, time):
    r28,r7,above30,above90,_,liquid,vol = info
    universe = SYMBOLS[:4] if rules=='original' else SYMBOLS
    a,b = r28.loc[time,universe],r7.loc[time,universe]
    if rules in ('proteccion','filtros','retener'):
        if not above90.loc[time]:
            return None,'btc_bajo_sma90'
    elif rules!='sin_btc' and not above30.BTC.loc[time]:
        return None,'btc_bajo_sma30'
    ok = a>0
    score = a
    if rules in ('momentum','proteccion','filtros','retener'):
        ok &= b>0
        score = .5*(a+b)
    if rules in ('proteccion','filtros','retener'):
        ok &= above30.loc[time,universe]
    if rules in ('filtros','retener'):
        ok &= liquid.loc[time,universe] & vol.loc[time,universe].between(.01,.08) & (a>=.034)
    return (score[ok].idxmax(),'seleccion') if ok.any() else (None,'sin_elegibles')


def plan(info, grid, rule, period, journal=None):
    active = None
    trades = []
    start_i = None
    epochs = np.flatnonzero((grid-ANCHOR).days%period==0)
    for i in epochs:
        candidate, reason = (selections(info,rule,grid[i]) if i+period<len(grid)
                             else (None,'limite_del_tramo'))
        keep = rule=='retener' and active is not None and active==candidate
        if journal:
            journal.record('rotacion',f'{rule}:{period}:{grid[i]}',grid[i],candidate,reason,
                {'regla':rule,'dias':period,'conserva':bool(keep),'tramo':str(grid[0].date())})
        if keep:
            continue
        if active is not None:
            trades.append((start_i,i,active))
        active = candidate
        start_i = i
    if active is not None:
        raise AssertionError('Quedó una posición después del límite')
    return trades


def settle(opening, grid, plans, cost):
    fee,spread,slip = cost
    fr = spread/2+slip
    nav = np.zeros(len(grid))
    tape = []
    exposed = 0
    for i,j,s in plans:
        o = opening[s]
        buy,sell = o[i]*(1+fr),o[j]*(1-fr)
        q = EXP/(buy*(1+fee))
        net = q*sell*(1-fee)-EXP
        nav[i:j] += q*o[i:j]*(1-fr)*(1-fee)-EXP
        nav[j:] += net
        exposed += j-i
        tape.append(dict(mercado=s,entrada=str(grid[i].date()),salida=str(grid[j].date()),
                         bruto=float(q*(o[j]-o[i])),comisiones=float(q*(buy+sell)*fee),neto=float(net)))
    return nav,tape,exposed


def passive(opening, syms, cost):
    fee,spread,slip = cost
    fr = spread/2+slip
    stake = EXP/len(syms)
    return sum(stake*opening[s]*(1-fr)*(1-fee)/(opening[s][0]*(1+fr)*(1+fee))-stake for s in syms)


def dd(nav):
    x = np.r_[0.,nav]
    return float(max(np.maximum.accumulate(x)-x))


def sign(values):
    blocks = np.diff(np.r_[0.,values[13::14]])
    nonzero = blocks[np.abs(blocks)>1e-10]
    n,k = len(nonzero),int((nonzero>0).sum())
    return sum(comb(n,i) for i in range(k,n+1))/2**n


def holm(values):
    p = np.array(values)
    order = np.argsort(p,kind='stable')
    adjusted = np.empty_like(p)
    adjusted[order] = np.minimum(1.,np.maximum.accumulate(p[order]*np.arange(len(p),0,-1)))
    return adjusted


def evaluate(data, span, journal):
    grid = pd.date_range(*span,freq='1D',inclusive='left',tz='UTC')
    info = features(data)
    bear = info[4].reindex(grid).to_numpy()
    opening = {s:x.open.reindex(grid).to_numpy() for s,x in data.items()}
    summary,ledger,plans = {},[],{}
    for rule,period in product(RULES,PERIODS):
        decisions = plan(info,grid,rule,period,journal)
        plans[rule,period] = [dict(entrada=str(grid[i].date()),salida=str(grid[j].date()),activo=s)
                              for i,j,s in decisions]
        universe = SYMBOLS[:4] if rule=='original' else SYMBOLS
        for label,cost in COSTS.items():
            nav,trades,active = settle(opening,grid,decisions,cost)
            hold = passive(opening,universe,cost)
            btc = passive(opening,['BTC'],cost)
            p = np.array([t['neto'] for t in trades])
            gains,losses = p[p>1e-10],p[p<-1e-10]
            changes = np.diff(np.r_[0.,nav])
            hold_changes = np.diff(np.r_[0.,hold])
            journal.record('resultado_rotacion',f'{span[0]}:{rule}:{period}:{label}',grid[-1],None,label,
                           {'neto':float(nav[-1]),'operaciones':len(p)})
            summary[rule,period,label] = dict(regla=rule,dias=period,escenario=label,
                operaciones=len(trades),ganancias=len(gains),perdidas=len(losses),
                efectividad=float(len(gains)/len(p)) if len(p) else None,
                neto=float(nav[-1]),patrimonio_final=CAP+float(nav[-1]),bruto=sum(t['bruto'] for t in trades),
                comisiones=sum(t['comisiones'] for t in trades), drawdown=dd(nav),
                neto_oper=float(nav[-1]/len(p)) if len(p) else None,
                pf=float(gains.sum()/-losses.sum()) if len(losses) else None,
                dias_expuestos=active,efectivo=0.,mantener=float(hold[-1]),mantener_btc=float(btc[-1]),
                drawdown_mantener=dd(hold),dias_bajistas=int(bear.sum()),
                neto_dias_bajistas=float(changes[bear].sum()),mantener_dias_bajistas=float(hold_changes[bear].sum()),
                p=max(sign(nav),sign(nav-hold)))
            ledger.extend(dict(regla=rule,dias=period,escenario=label,**t) for t in trades)
    return summary,ledger,plans


def pick(dev):
    names = []
    for rule,k in product(RULES,PERIODS):
        b,s = dev[rule,k,'base'],dev[rule,k,'estres']
        if (s['operaciones']>=100 and (b['pf'] or 0)>1.3 and s['neto']>max(0,s['mantener']) and
            (s['neto_oper'] or 0)>=.02):
            names.append([rule,k])
    return names


def write_csv(path, rows):
    with path.open('w',newline='',encoding='utf-8') as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--datos',type=Path,required=True)
    parser.add_argument('--salida',type=Path,required=True)
    a = parser.parse_args()
    a.salida.mkdir(parents=True,exist_ok=True)
    db = Memory(a.salida/'memoria-laboratorio.sqlite')
    dev,_,_ = evaluate(load(a.datos,DEV[1]),DEV,db)
    selected = pick(dev)
    write_csv(a.salida/'desarrollo.csv',list(dev.values()))
    sealed = dict(elegibles=selected, fin_desarrollo=DEV[1], huellas={
       p.name:sha(p.read_bytes()) for p in (HERE/'protocolo.md',Path(__file__),HERE/'descarga.py')})
    (a.salida/'sello.json').write_text(json.dumps(sealed,indent=2)+'\n')
    print('Reglas selladas antes de leer el bloque final:',selected,flush=True)
    final,ledger,plans = evaluate(load(a.datos,END),FINAL,db)
    keys = list(product(RULES,PERIODS))
    for (r,k),p in zip(keys,holm([final[r,k,'estres']['p'] for r,k in keys])):
        b,s = final[r,k,'base'],final[r,k,'estres']
        good = ([r,k] in selected and s['operaciones']>=200 and (b['pf'] or 0)>1.3 and
                b['neto']>0 and s['neto']>max(0,s['mantener']) and (s['neto_oper'] or 0)>=.02 and p<=.05)
        for x in (b,s):
            x.update(p_holm=float(p),aprobada=bool(good))
    write_csv(a.salida/'final.csv',list(final.values()))
    write_csv(a.salida/'operaciones.csv',ledger)
    (a.salida/'planes.json').write_text(json.dumps({f'{r}:{k}':v for (r,k),v in plans.items()},indent=2)+'\n')
    print('Hipótesis evaluadas:',len(keys),'aprobadas:',sum(final[r,k,'estres']['aprobada'] for r,k in keys))


if __name__=='__main__':
    main()
