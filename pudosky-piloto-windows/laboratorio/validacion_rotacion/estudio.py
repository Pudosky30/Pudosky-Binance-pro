"""Ampliación preespecificada de la rotación, sin selección de parámetros."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(ROOT),str(HERE.parent/'rotacion')]
from ciclos_estudio import bootstrap, simulate
from investigar import dd, passive, write_csv
from memoria import Memory
from rotacion_congelada import elegir
from descargar import END,PANELS,source,tasks

COSTS={'base':(.001,.0006,.0003),'estres':(.002,.0012,.0008),'extremo':(.003,.002,.0015)}


def sha(x):
    return hashlib.sha256(x).hexdigest()


def load(path):
    groups=defaultdict(list)
    m=json.loads((path/'manifiesto.json').read_bytes())
    ix={(r['panel'],r['symbol'],r['start'],r['end']):r for r in m}
    if len(m)!=len(ix) or set(ix)!={(p,*z) for p,z in tasks()}:
        raise ValueError('Cobertura distinta al protocolo')
    for cohort,(s,start,end) in tasks():
        raw=gzip.decompress((path/cohort/s/f'{start}.json.gz').read_bytes())
        if sha(raw)!=ix[cohort,s,start,end]['sha256']:
            raise ValueError(f'SHA-256 incompatible en {cohort}/{s}')
        a=np.array([r[:9] for r in json.loads(raw)],float)
        if (not np.array_equal(a[:,0],np.arange(start,end,source.BAR)) or
            not np.array_equal(a[:,6],a[:,0]+source.BAR-1) or not np.isfinite(a).all() or
            np.any(a[:,3]<=0) or np.any(a[:,2]<np.maximum(a[:,1],a[:,4])) or
            np.any(a[:,3]>np.minimum(a[:,1],a[:,4])) or np.any(a[:,[5,7,8]]<0)):
            raise ValueError(f'OHLCV inválido: {cohort}/{s}')
        groups[cohort,s[:-4]].append(pd.DataFrame(a[:,[1,4]],columns=['open','close'],
            index=pd.to_datetime(a[:,0].astype('int64'),unit='ms',utc=True)))
    return {k:pd.concat(v) for k,v in groups.items()}


def plan(data,syms,grid,remember=None):
    c=pd.DataFrame({s:d.close for s,d in data.items()})
    r28=c.pct_change(28,fill_method=None).shift()
    r7=c.pct_change(7,fill_method=None).shift()
    trend=c.BTC.shift()>c.BTC.rolling(30).mean().shift()
    orders=[]
    for i in np.flatnonzero(grid.dayofweek==0):
        t=grid[i]
        s,why=elegir(syms,r28.loc[t],r7.loc[t],bool(trend.at[t]),r28.at[t,'BTC'])
        if i+7>=len(grid):
            s,why=None,'limite_del_bloque'
        if s:
            orders.append((i,i+7,s))
        if remember:
            remember(t,s,why)
    return orders


def monthly(nav,grid):
    return pd.Series(np.diff(np.r_[0.,nav]),index=grid).resample('MS').sum()


def stats(p,nav,m):
    p=np.asarray(p)
    loss=-p[p<-1e-10].sum()
    return dict(operaciones=len(p),neto=float(nav[-1]),pf=float(p[p>1e-10].sum()/loss) if loss else None,
        drawdown=dd(nav),peor_mes=float(m.min()),desv_mensual=float(m.std()),
        meses_positivos=int((m>1e-9).sum()),meses_negativos=int((m<-1e-9).sum()),meses_planos=int((abs(m)<=1e-9).sum()))


def infer(m,hold):
    p=[max(bootstrap(x.to_numpy(),3),bootstrap(x.to_numpy(),6)) for x in (m,m-hold)]
    return dict(p_efectivo=p[0],p_cesta=p[1],p=max(p))


def run(data,out,old):
    db=Memory(out/'memoria-validacion.sqlite')
    metrics, rows, ledger, exposure, influence, aggregate=[],[],[],[],[],[]
    monthly_lookup={}
    for cohort,(_,start,syms) in PANELS.items():
        grid=pd.date_range(start,END,tz='UTC',freq='1D',inclusive='left')
        ordered={s:data[cohort,s] for s in ('BTC',*syms)}
        orders=plan(ordered,syms,grid,lambda t,s,r:db.record('decision_validacion',f'{cohort}:{t}',t,s,r,{'cohorte':cohort}))
        opening={s:ordered[s].open.reindex(grid).to_numpy() for s in syms}
        for name,cost in COSTS.items():
            nav,days,tape=simulate(opening,grid,orders,cost)
            hold=passive(opening,syms,cost)
            m,b=monthly(nav,grid),monthly(hold,grid)
            monthly_lookup[cohort,name]=pd.DataFrame({'neto':m,'cesta':b})
            vals=[t['neto'] for t in tape]
            row=dict(cohorte=cohort,escenario=name,**stats(vals,nav,m),
                cesta=float(hold[-1]),drawdown_cesta=dd(hold),dias_expuesto=int(days.sum()),
                **{k:sum(t[k] for t in tape) for k in ('bruto','comisiones','spread','deslizamiento')},**infer(m,b))
            metrics.append(row)
            db.record('resumen_validacion',f'{cohort}:{name}',grid[-1],None,name,row)
            ledger.extend(dict(cohorte=cohort,escenario=name,**t) for t in tape)
            for t in m.index:
                rows.append(dict(cohorte=cohort,escenario=name,mes=str(t.date()),neto=float(m[t]),cesta=float(b[t])))
            if name=='estres':
                for s in syms:
                    p=[t['neto'] for t in tape if t['mercado']==s]
                    exposure.append(dict(cohorte=cohort,activo=s,operaciones=len(p),neto=sum(p),
                                         neto_sin_activo=nav[-1]-sum(p)))
    table=pd.DataFrame(ledger)
    for name in COSTS:
        m=pd.concat([monthly_lookup[c,name] for c in PANELS]).groupby(level=0).mean()
        t=table[table.escenario==name]
        net=float(t.neto.sum())
        aggregate.append(dict(escenario=name,operaciones=len(t),semanas_nuevas=t.entrada.nunique(),
          neto_suma_cohortes=net,neto_operacion=net/len(t),
          pf=t.neto.clip(lower=0).sum()/-t.neto.clip(upper=0).sum(),
          neto_serie_mensual_media=float(m.neto.sum()),cesta_serie_mensual_media=float(m.cesta.sum()),
          meses_serie=len(m),meses_positivos=int((m.neto>1e-9).sum()),
          meses_negativos=int((m.neto<-1e-9).sum()),meses_planos=int((abs(m.neto)<=1e-9).sum()),
          peor_mes=float(m.neto.min()),drawdown_mensual=dd(m.neto.cumsum().to_numpy()),**infer(m.neto,m.cesta)))
        if name=='estres':
            for omissions,by in [('sin_una_mejor',t.nlargest(1,'neto')),('sin_cinco_mejores',t.nlargest(5,'neto'))]:
                influence.append(dict(exclusion=omissions,operaciones_retiradas=len(by),neto_restante=net-by.neto.sum()))
            for panel in PANELS:
                d=t[t.cohorte==panel]
                others=pd.concat([monthly_lookup[c,name] for c in PANELS if c!=panel]).groupby(level=0).mean()
                influence.append(dict(exclusion='sin_cohorte_'+panel,operaciones_retiradas=len(d),
                    neto_restante=net-d.neto.sum(),p_sin_cohorte=infer(others.neto,others.cesta)['p']))
            for x in influence: x.setdefault('p_sin_cohorte',None)
    summary=dict(previas=102,union_descriptiva_semanas=int(len(set(table.entrada)|old)),
                 semanas_distintas_nuevas=int(table.entrada.nunique()))
    b,s=aggregate[:2]
    summary['pasa']=bool(s['semanas_nuevas']>=200 and b['neto_suma_cohortes']>0 and b['pf']>1.3 and
        s['neto_operacion']>=.02 and s['neto_serie_mensual_media']>max(0,s['cesta_serie_mensual_media']) and s['p']<=.05)
    for path,values in [('por-cohorte',metrics),('mensual',rows),('operaciones',ledger),
                        ('por-activo',exposure),('influencia',influence),('resumen',aggregate)]:
        write_csv(out/(path+'.csv'),values)
    (out/'decision.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('datos',type=Path)
    p.add_argument('salida',type=Path)
    p.add_argument('--previas',type=Path,required=True)
    a=p.parse_args()
    a.salida.mkdir(parents=True,exist_ok=True)
    files=[HERE/'protocolo.md',Path(__file__),ROOT/'rotacion_congelada.py',HERE/'descargar.py']
    (a.salida/'sello.json').write_text(json.dumps({x.name:sha(x.read_bytes()) for x in files},indent=2)+'\n')
    prior=pd.read_csv(a.previas)
    old=set(prior.loc[(prior.regla=='momentum_efectivo')&(prior.escenario=='estres'),'entrada'])
    assert len(old)==102
    run(load(a.datos),a.salida,old)


if __name__=='__main__':
    main()
