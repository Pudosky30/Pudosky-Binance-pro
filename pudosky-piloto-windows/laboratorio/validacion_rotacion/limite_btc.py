"""Cota de calendario bajo las condiciones BTC de la regla congelada."""
import argparse
import gzip
import json
from pathlib import Path

import pandas as pd

from descargar import END,source

FIRST='2017-08-17'


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('salida',type=Path)
    args=cli.parse_args()
    args.salida.mkdir(parents=True,exist_ok=True)
    result,series=[],[]
    last=source.millis(END)
    for start in range(source.millis(FIRST),last,source.BAR*1000):
        finish=min(last,start+1000*source.BAR)
        row=source.download(args.salida,('BTCUSDT',start,finish))
        result.append(row)
        raw=gzip.decompress((args.salida/'BTCUSDT'/f'{start}.json.gz').read_bytes())
        series.extend((row[0],float(row[4])) for row in json.loads(raw))
    x=pd.Series({pd.Timestamp(t,unit='ms',tz='UTC'):p for t,p in series}).sort_index()
    assert (x.index.to_series().diff().dropna()==pd.Timedelta(days=1)).all()
    ok=(x.shift()>x.rolling(30).mean().shift())&(x.pct_change(28).shift()>0)&(x.index.day_of_week==0)
    ok &= x.index+pd.Timedelta(days=7)<pd.Timestamp(END,tz='UTC')
    summary={'desde_archivo':FIRST,'hasta_excluida':END,'maximo_teorico':int(ok.sum()),
             'maximo_desde_inicio_A':int(ok.loc['2018-09-03':].sum()),
             'fuentes':result}
    (args.salida/'limite.json').write_text(json.dumps(summary,indent=2)+'\n')
    print('Cota BTC en calendario A:',summary['maximo_desde_inicio_A'],'desde el inicio de Binance:',summary['maximo_teorico'])


if __name__=='__main__':
    main()
