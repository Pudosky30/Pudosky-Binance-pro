"""Descarga reproducible, reanudable y de solo lectura de Binance Public Data API."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

HOST = 'https://data-api.binance.vision/api/v3/klines'
SYMBOLS = ('BTC ETH BNB SOL').split()
BEGIN, END = '2022-12-01', '2024-03-01'
BAR = 3_600_000
OUTAGE = 1679662800000  # 2023-03-24T13:00:00Z, hueco verificado en el endpoint.


def millis(date):
    return int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp() * 1000)


def chunks():
    first, last = millis(BEGIN), millis(END)
    for symbol in SYMBOLS:
        for start in range(first, last, 1000 * BAR):
            yield symbol + 'USDT', start, min(start + 1000 * BAR, last)


def download(root, task):
    symbol, start, end = task
    query = dict(symbol=symbol, interval='1h', startTime=start, endTime=end-1, limit=1000)
    url = HOST+'?'+urlencode(query)
    folder = root/symbol
    folder.mkdir(exist_ok=True, parents=True)
    base = folder/str(start)
    data, stamp = base.with_suffix('.json.gz'), base.with_suffix('.meta.json')
    if data.exists() and stamp.exists():
        info = json.loads(stamp.read_text())
        try:
            raw = gzip.decompress(data.read_bytes())
        except (OSError, EOFError):
            raw = b''
        if info.get('url') == url and hashlib.sha256(raw).hexdigest() == info.get('sha256'):
            return info
    for attempt in range(5):
        try:
            with urlopen(url, timeout=35) as response:
                raw = response.read()
            break
        except (URLError, TimeoutError) as error:
            if attempt == 4 or (isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504)):
                raise RuntimeError(f'{symbol} {start}: {error}') from error
            retry_after = error.headers.get('Retry-After') if isinstance(error, HTTPError) else None
            time.sleep(max(2**attempt, int(retry_after or 0)))
    rows = json.loads(raw)
    timestamps = [row[0] for row in rows] if isinstance(rows,list) else []
    full = list(range(start,end,BAR))
    without_outage = [t for t in full if t!=OUTAGE]
    if timestamps not in (full,without_outage):
        raise ValueError(f'Velas ausentes o fuera de rango: {symbol} {start} ({len(rows)})')
    info = dict(symbol=symbol, start=start, end=end, rows=len(rows), url=url,
                sha256=hashlib.sha256(raw).hexdigest(),
                huecos=[OUTAGE] if len(timestamps)!=len(full) else [])
    tmp_data, tmp_stamp = data.with_suffix('.tmp.gz'), stamp.with_suffix('.tmp.json')
    tmp_data.write_bytes(gzip.compress(raw, compresslevel=5, mtime=0))
    tmp_data.replace(data)
    tmp_stamp.write_text(json.dumps(info, sort_keys=True), encoding='utf-8')
    tmp_stamp.replace(stamp)
    return info


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--datos', type=Path, default=Path('datos'))
    parser.add_argument('--hilos', type=int, default=12, choices=range(1,17), metavar='1-16')
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.hilos) as pool:
        results = []
        for i, info in enumerate(pool.map(lambda task: download(args.datos, task), chunks()), 1):
            results.append(info)
            if i % 100 == 0:
                print(f'{i} respuestas verificadas', flush=True)
    manifest = args.datos/'manifiesto.json'
    manifest.write_text(json.dumps(results, indent=2)+'\n', encoding='utf-8')
    print(f'{len(results)} respuestas, {sum(x["rows"] for x in results)} velas de Binance Spot', flush=True)


if __name__ == '__main__':
    main()
