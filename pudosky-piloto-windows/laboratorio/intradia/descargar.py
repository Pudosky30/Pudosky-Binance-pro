"""Archivo público de investigación, separado del transporte de ejecución."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
import argparse
import gzip
import hashlib
import json
import time

PAIRS = ('BTC','ETH','SOL','XRP','BNB','ADA','LINK','DOGE')
START, END = '2026-06-15', '2026-12-01'
BAR = 300_000


def milli(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()*1000)


def tasks():
    for name in PAIRS:
        for start in range(milli(START),milli(END),1000*BAR):
            yield name,start,min(start+1000*BAR,milli(END))


def frame(root, item):
    name,start,end=item
    base=root/name
    base.mkdir(parents=True,exist_ok=True)
    path=base/f'{start}.json.gz'
    address='https://data-api.binance.vision/api/v3/klines?'+urlencode(
        dict(symbol=name+'USDT',interval='5m',startTime=start,endTime=end-1,limit=1000))
    if path.exists():
        raw=gzip.decompress(path.read_bytes())
    else:
        for attempt in range(4):
            try:
                with urlopen(address,timeout=20) as response:
                    raw=response.read()
                break
            except OSError:
                if attempt==3:
                    raise
                time.sleep(attempt+1)
    rows=json.loads(raw)
    if [r[0] for r in rows]!=list(range(start,end,BAR)) or any(r[6]!=r[0]+BAR-1 for r in rows):
        raise ValueError(f'Continuidad no verificada: {name}, {start}')
    if not path.exists():
        path.write_bytes(gzip.compress(raw,mtime=0))
    return dict(activo=name,start=start,end=end,filas=len(rows),url=address,
                sha256=hashlib.sha256(raw).hexdigest())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('datos',type=Path)
    o=p.parse_args()
    with ThreadPoolExecutor(max_workers=12) as pool:
        rows=list(pool.map(lambda i:frame(o.datos,i),tasks()))
    (o.datos/'manifiesto.json').write_text(json.dumps(rows,indent=2)+'\n')
    print(len(rows),'páginas;',sum(x['filas'] for x in rows),'velas')
