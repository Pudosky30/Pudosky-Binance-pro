"""Laboratorio offline, separado de la configuración de Freqtrade."""
import argparse
from dataclasses import asdict, dataclass
import gzip
import hashlib
import json
from math import comb
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mercado import daily_features
from descarga import BAR, BEGIN, OUTAGE, SYMBOLS, chunks, millis

HERE = Path(__file__).resolve().parent
COST = {'base': (.001,.0006,.0003), 'estres': (.002,.0012,.0008)}
DESARROLLO = ('2023-01-01','2023-11-01')
FINAL = ('2023-11-01','2024-03-01')


def load(path, end):
    results = {}
    manifest = json.loads((path/'manifiesto.json').read_bytes())
    verified = {(r['symbol'],r['start']):r for r in manifest}
    for asset in SYMBOLS:
        s = asset+'USDT'
        bars = []
        for symbol,start,stop in chunks():
            if s!=symbol or start>=millis(end):
                continue
            raw = gzip.decompress((path/s/f'{start}.json.gz').read_bytes())
            if hashlib.sha256(raw).hexdigest()!=verified[s,start]['sha256']:
                raise ValueError(f'Huella incompatible: {s} {start}')
            a = np.array([r[:8] for r in json.loads(raw)],float)
            a = a[a[:,0]<millis(end)]
            expected = np.arange(start,min(stop,millis(end)),BAR)
            if (not (np.array_equal(a[:,0],expected) or np.array_equal(a[:,0],expected[expected!=OUTAGE])) or
                np.any((a[:,6]!=a[:,0]+BAR-1) & (a[:,0]!=OUTAGE-BAR)) or not np.isfinite(a).all() or
                np.any(a[:,3]<=0) or np.any(a[:,2]<np.maximum(a[:,1],a[:,4])) or
                np.any(a[:,3]>np.minimum(a[:,1],a[:,4])) or np.any(a[:,[5,7]]<0)):
                raise ValueError(f'OHLCV inválido: {s} {start}')
            bars.append(a[a[:,6]==a[:,0]+BAR-1])
        a = np.concatenate(bars)
        index = pd.to_datetime(a[:,0].astype('int64'),unit='ms',utc=True)
        results[s] = pd.DataFrame(a[:,1:6],index=index,columns=['open','high','low','close','volume'])
        expected = pd.date_range(BEGIN,end,freq='1h',tz='UTC',inclusive='left')
        missing = {int(t.timestamp()*1000) for t in expected.difference(index)}
        if not missing.issubset({OUTAGE-BAR,OUTAGE}):
            raise ValueError(f'Horas faltantes no reconocidas en {s}')
        results[s] = results[s].reindex(expected)
    return results


def setup(data):
    daily = {s:daily_features(d) for s,d in data.items()}
    btc = daily['BTCUSDT']
    btc_ok = btc.close>btc.sma30
    rotation = pd.DataFrame({s:d.close.pct_change(28,fill_method=None) for s,d in daily.items()})
    plans = {'rotacion_semanal_v1':[], 'compresion_diaria_v1':[]}
    for t,r in rotation.iterrows():
        if t.weekday()==0 and btc_ok.loc[t] and r.notna().all() and r.max()>0:
            plans['rotacion_semanal_v1'].append((t,r.idxmax(),168))
    for s,d in daily.items():
        plans['compresion_diaria_v1'].extend(
            (t,s,72) for t in d.index[d.breakout & btc_ok])
    return {k:sorted(v) for k,v in plans.items()}


@dataclass(frozen=True)
class Trade:
    par: str
    entrada: str
    salida: str
    bruto: float
    comision: float
    neto: float


def simulate(data, opportunities, span, cost, limit):
    fee, spread, slip = cost
    friction = spread/2+slip
    start,end = (pd.Timestamp(x,tz='UTC') for x in span)
    grid = pd.date_range(start,end,freq='1h',inclusive='left')
    nav = np.zeros(len(grid))
    bench = np.zeros(len(grid))
    prices = {s:d.open.reindex(grid).to_numpy() for s,d in data.items()}
    marks = {s:pd.Series(o).ffill().to_numpy() for s,o in prices.items()}
    for o in marks.values():
        stake = limit/len(prices)
        q = stake/(o[0]*(1+friction)*(1+fee))
        bench += q*o*(1-friction)*(1-fee)-stake
    exits = {}
    trades = []
    for t,s,hours in opportunities:
        i = (t-start)//pd.Timedelta(hours=1)
        j = i+hours
        if i<0 or j>=len(grid) or i<exits.get(s,0):
            continue
        o = prices[s]
        if not np.isfinite(o[i]):
            continue
        while not np.isfinite(o[j]):
            j += 1
            if j==len(grid):
                raise ValueError('Salida fuera de tramo después de interrupción')
        buy, sell = o[i]*(1+friction),o[j]*(1-friction)
        q = 10/(buy*(1+fee))
        net = q*sell*(1-fee)-10
        nav[i:j] += q*marks[s][i:j]*(1-friction)*(1-fee)-10
        nav[j:] += net
        exits[s] = j
        trades.append(Trade(s,str(grid[i]),str(grid[j]),q*(o[j]-o[i]),q*(buy+sell)*fee,net))
    return nav,bench,trades


def risk_metrics(nav,bench,trades):
    pos = [t.neto for t in trades if t.neto>0]
    neg = [t.neto for t in trades if t.neto<0]
    expanded = np.r_[0,nav]
    return dict(operaciones=len(trades),ganancias=len(pos),perdidas=len(neg),
                neto=float(nav[-1]),bruto=sum(t.bruto for t in trades),comisiones=sum(t.comision for t in trades),
                pf=sum(pos)/-sum(neg) if neg else None,comprar_mantener=float(bench[-1]),efectivo=0.,
                drawdown=float(np.max(np.maximum.accumulate(expanded)-expanded)),
                neto_operacion=float(nav[-1]/len(trades)) if len(trades) else None)


def signs(a):
    returns = np.diff(np.r_[0.,a[14*24-1::14*24]])
    n = sum(abs(returns)>1e-9)
    k = sum(returns>1e-9)
    return sum(comb(int(n),i) for i in range(k,n+1))/2**n


def phase(path, span, output):
    data = load(path,span[1])
    rows = {}
    for rule,plans in setup(data).items():
        rows[rule] = {}
        for label,cost in COST.items():
            nav,bench,trades = simulate(data,plans,span,cost,10 if rule=='rotacion_semanal_v1' else 40)
            rows[rule][label] = risk_metrics(nav,bench,trades)
            if label=='estres':
                rows[rule][label]['p_ajustada'] = float(min(1,2*max(signs(nav),signs(nav-bench))))
            output[rule,label] = [asdict(t) for t in trades]
    return rows


def valid(s):
    return s['neto']>max(0,s['comprar_mantener'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--datos', type=Path, required=True)
    parser.add_argument('--salida', type=Path, required=True)
    args = parser.parse_args()
    args.salida.mkdir(parents=True,exist_ok=True)
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
              [HERE/'protocolo.md',Path(__file__),HERE.parent/'mercado.py']}
    trades = {}
    dev = phase(args.datos,DESARROLLO,trades)
    selected = {r:valid(x['estres']) and (x['base']['pf'] or 0)>1.3 for r,x in dev.items()}
    seal = dict(huellas=hashes,seleccion=selected,desarrollo=dev)
    (args.salida/'sello-desarrollo.json').write_text(json.dumps(seal,indent=2),encoding='utf-8')
    final = phase(args.datos,FINAL,trades)
    for r,y in final.items():
        x = y['estres']
        y['evidencia_suficiente'] = (selected[r] and y['base']['neto']>0 and (y['base']['pf'] or 0)>1.3 and
            x['operaciones']>=200 and valid(x) and (x['neto_operacion'] or 0)>=.02 and x['p_ajustada']<=.05)
    results = dict(desarrollo=dev,final=final,intervalo_final=FINAL,huellas=hashes)
    (args.salida/'resultado.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    (args.salida/'operaciones-final.json').write_text(json.dumps(
        {f'{r}:{c}':t for (r,c),t in trades.items()},indent=2)+'\n',encoding='utf-8')
    print(json.dumps(final,indent=2))


if __name__=='__main__':
    main()
