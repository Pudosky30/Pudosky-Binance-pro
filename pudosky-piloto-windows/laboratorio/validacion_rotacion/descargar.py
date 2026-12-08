"""Descarga de mercados públicos de Binance para las tres cohortes fijas."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path

END = '2026-12-01'
PANELS = {
    'A':('2018-07-25','2018-09-03',('NEO','TRX','VET','QTUM')),
    'B':('2019-10-01','2020-01-01',('DASH','ZEC','BAT','ZRX')),
    'C':('2025-09-01','2026-01-01',('ATOM','ETC','XLM','XTZ')),
}
spec = importlib.util.spec_from_file_location('fuente_diaria',Path(__file__).resolve().parents[1]/'rotacion'/'ciclos_descarga.py')
source = importlib.util.module_from_spec(spec)
spec.loader.exec_module(source)


def tasks():
    for panel,(warm,_,syms) in PANELS.items():
        for s in ('BTC',*syms):
            for start in range(source.millis(warm),source.millis(END),1000*source.BAR):
                yield panel,(s+'USDT',start,min(start+1000*source.BAR,source.millis(END)))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('datos',type=Path)
    a=p.parse_args()
    def get(t):
        panel,task=t
        return dict(panel=panel,**source.download(a.datos/panel,task))
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows=list(pool.map(get,tasks()))
    (a.datos/'manifiesto.json').write_text(json.dumps(rows,indent=2)+'\n')
    print(len(rows),'respuestas,',sum(r['rows'] for r in rows),'velas verificadas')


if __name__=='__main__':
    main()
