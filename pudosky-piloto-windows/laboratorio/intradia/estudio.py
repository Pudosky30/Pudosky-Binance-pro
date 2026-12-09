"""Comparación causal de entrada inmediata y confirmada, con una cartera."""
from argparse import ArgumentParser
from collections import Counter
import gzip
import hashlib
import json
from math import comb
from pathlib import Path
import sys

import numpy as np
import pandas as pd

BASE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(BASE))
from intradia_reglas import DAILY_LOSS, MAX_HOLD, STEP, confirmed, day_of, features, order_plan, pause_reason
from descargar import PAIRS, tasks, BAR

COSTS={'base':(.001,.0006),'estres':(.002,.0014)}
SPANS={'desarrollo':('2026-07-01','2026-09-01'),'fuera_muestra':('2026-09-01','2026-12-01')}


def load(root):
    m=json.loads((root/'manifiesto.json').read_text())
    index={(r['activo'],r['start'],r['end']):r for r in m}
    assert len(index)==len(m) and set(index)==set(tasks()),'Cobertura no prevista'
    data={s:[] for s in PAIRS}
    for s,a,b in tasks():
        raw=gzip.decompress((root/s/f'{a}.json.gz').read_bytes())
        assert hashlib.sha256(raw).hexdigest()==index[s,a,b]['sha256']
        f=np.asarray([r[:8] for r in json.loads(raw)],dtype=float)
        assert np.array_equal(f[:,0],np.arange(a,b,BAR)) and (f[:,6]==f[:,0]+BAR-1).all()
        assert np.isfinite(f).all() and (f[:,3]>0).all() and (f[:,5]>=0).all() and (f[:,7]>=0).all()
        assert (f[:,2]>=np.maximum(f[:,1],f[:,4])).all() and (f[:,3]<=np.minimum(f[:,1],f[:,4])).all()
        data[s].append(pd.DataFrame(f[:,[1,2,3,4,5,7]],columns=['open','high','low','close','volume','quote'],
                          index=pd.to_datetime(f[:,0].astype('int64'),unit='ms',utc=True)))
    return {s:features(pd.concat(parts)) for s,parts in data.items()}


def experiment(data, span, delay, cost):
    a,b=(pd.Timestamp(d,tz='UTC') for d in span)
    grid=data[PAIRS[0]].loc[(data[PAIRS[0]].index>=a)&(data[PAIRS[0]].index<b)].index
    f,slip=cost
    buy_factor,sell_factor=(1+f)*(1+slip),(1-f)*(1-slip)
    cash=100.
    position=None
    ledger,curve,closed=[],[],[]
    rejects=Counter()
    # Los índices globales son idénticos por la verificación de cobertura.
    offset=data[PAIRS[0]].index.get_loc(grid[0])
    rows={p:list(x.to_dict(orient='records')) for p,x in data.items()}
    signals={p:set(np.flatnonzero(data[p].signal.to_numpy())) for p in PAIRS}
    for i,t in enumerate(grid,start=offset):
        final=i==offset+len(grid)-1
        if position:
            pair=position['par']
            r=rows[pair][i]
            exit_at,reason=None,None
            if r['open']<=position['stop']:
                exit_at,reason=r['open'],'stop'
            elif r['open']>=position['target']:
                exit_at,reason=position['target'],'objetivo'
            elif final or t-position['entrada']>=MAX_HOLD or not rows[pair][i-1]['bull']:
                exit_at,reason=r['open'],('corte' if final else 'tiempo_o_tendencia')
            elif r['low']<=position['stop']:
                exit_at,reason=position['stop'],'stop'
            elif r['high']>=position['target']:
                exit_at,reason=position['target'],'objetivo'
            if reason:
                proceeds=position['qty']*exit_at*sell_factor
                net=proceeds-10
                cash+=proceeds
                ledger.append(dict(par=pair,entrada=position['entrada'],salida=t,
                  hora_bogota=position['entrada'].tz_convert('America/Bogota').hour,regimen='alcista',
                  compra=position['buy'],venta=exit_at,motivo=reason,neto=net,
                  comisiones=position['qty']*(position['buy']*(1+slip)+exit_at*(1-slip))*f))
                closed.append((t,net))
                position=None
                curve.append(cash)
                # Una salida intravela no puede liberar capital en la apertura ya pasada.
                continue
        index=i-delay-1
        if not position and not final and index>=offset:
            candidates=[]
            for p in PAIRS:
                if index not in signals[p]:
                    continue
                signal, current = rows[p][index],rows[p][i]
                if delay and not confirmed(signal,rows[p][i-1]):
                    rejects['confirmacion_fallida']+=1
                    continue
                plan,reason=order_plan(signal,float(current['open']),f,slip)
                if not plan:
                    rejects[reason]+=1
                else:
                    candidates.append((-signal['vrel'],p,current['open'],plan))
            if candidates:
                stop=pause_reason(closed,t)
                _,p,entry,plan=min(candidates)
                losses=-sum(min(0,v) for stamp,v in closed if day_of(stamp)==day_of(t))
                if stop or losses+10*plan.loss_fraction>DAILY_LOSS or cash<10:
                    rejects[stop or 'capital_o_riesgo']+=1
                else:
                    cash-=10
                    position=dict(par=p,entrada=t,stop=plan.stop,target=plan.objective,buy=entry,
                                  qty=10/(entry*buy_factor))
                    # La posición existe desde la apertura y puede tocar stop/objetivo en esa misma vela.
                    rr=rows[p][i]
                    touched=rr['low']<=plan.stop or rr['high']>=plan.objective
                    if touched:
                        out=plan.stop if rr['low']<=plan.stop else plan.objective
                        net=position['qty']*out*sell_factor-10
                        cash+=net+10
                        ledger.append(dict(par=p,entrada=t,salida=t,hora_bogota=t.tz_convert('America/Bogota').hour,
                          regimen='alcista',compra=entry,venta=out,motivo='stop' if out==plan.stop else 'objetivo',
                          neto=net,comisiones=position['qty']*(entry*(1+slip)+out*(1-slip))*f))
                        closed.append((t,net))
                        position=None
        mark=cash+(position['qty']*rows[position['par']][i]['close']*sell_factor if position else 0.)
        curve.append(mark)
    assert position is None
    eq=pd.Series(curve,index=grid)
    basket=pd.Series(np.mean([data[p].open.reindex(grid).to_numpy()/data[p].open.at[grid[0]] for p in PAIRS],
             axis=0)*10*sell_factor/buy_factor-10,index=grid)
    weekly=eq.resample('W-MON',closed='left',label='left').last()
    d=weekly.diff()
    d.iloc[0]=weekly.iloc[0]-100
    passive=basket.resample('W-MON',closed='left',label='left').last()
    dp=passive.diff()
    dp.iloc[0]=passive.iloc[0]
    values=np.asarray([r['neto'] for r in ledger])
    pf=values[values>0].sum()/abs(values[values<0].sum()) if (values<0).any() else None
    by_asset={p:sum(r['neto'] for r in ledger if r['par']==p) for p in PAIRS}
    market=pd.DataFrame({p:data[p].loc[grid,'bull'].astype(int)-data[p].loc[grid,'bear'].astype(int) for p in PAIRS})
    broad=market.mean(axis=1)
    change=eq.diff()
    change.iloc[0]=eq.iloc[0]-100
    regime={'alcista':float(change[broad>=.25].sum()),'bajista':float(change[broad<=-.25].sum()),
            'lateral':float(change[abs(broad)<.25].sum())}
    return dict(n=len(values),dias_distintos=len({day_of(r['salida']) for r in ledger}),
      semanas_distintas=len({r['salida'].isocalendar()[:2] for r in ledger}),aciertos=int((values>0).sum()),
      perdidas=int((values<0).sum()),profit_factor=pf,neto=float(cash-100),cesta=float(basket.iloc[-1]),
      media_ganancia=float(values[values>0].mean()) if (values>0).any() else None,
      media_perdida=float(values[values<0].mean()) if (values<0).any() else None,
      drawdown=float((eq.cummax().clip(lower=100)-eq).max()),comisiones=sum(r['comisiones'] for r in ledger),
      p_efectivo=signs(d),p_cesta=signs(d-dp),mensual={str(k.date()):float(v) for k,v in
       change.resample('MS').sum().items()},regimen_cartera=regime,
      neto_sin_cinco_mejores=float(cash-100-sum(sorted([x for x in values if x>0],reverse=True)[:5])),
      neto_sin_mejor_activo=float(cash-100-max(0,max(by_asset.values()))),por_activo=by_asset,
      por_hora_bogota=dict(Counter(r['hora_bogota'] for r in ledger)),rechazos=dict(rejects)),ledger


def signs(x):
    v=np.asarray(x)
    n,k=int((abs(v)>1e-9).sum()),int((v>1e-9).sum())
    return sum(comb(n,j) for j in range(k,n+1))/2**n


if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('datos',type=Path)
    p.add_argument('salida',type=Path)
    a=p.parse_args()
    a.salida.mkdir(exist_ok=True,parents=True)
    watched=(Path(__file__),Path(__file__).with_name('protocolo.md'),BASE/'intradia_reglas.py')
    (a.salida/'sello.json').write_text(json.dumps({x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in watched},indent=2)+'\n')
    data=load(a.datos)
    report={}
    for scope,span in SPANS.items():
        report[scope]={}
        for name,delay in [('inmediata',0),('confirmada',1)]:
            report[scope][name]={}
            for label,cost in COSTS.items():
                stats,tape=experiment(data,span,delay,cost)
                report[scope][name][label]=stats
                serial=[dict(r,entrada=r['entrada'].isoformat(),salida=r['salida'].isoformat()) for r in tape]
                pd.DataFrame(serial).to_csv(a.salida/f'{scope}-{name}-{label}.csv',index=False)
    (a.salida/'resultado.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
