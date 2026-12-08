"""Transporte HTTP de mercado limitado a lecturas públicas de Binance Spot DEMO."""
import asyncio
from importlib.metadata import version
import json
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError

HOST = 'demo-api.binance.com'
ORIGIN = 'https://'+HOST
ALLOWED = frozenset('/api/v3/'+p for p in
    ('time','exchangeInfo','klines','depth','ticker/bookTicker','ticker/24hr','ticker/price'))
READY = False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def permit(url, method='GET', headers=None, body=None):
    parsed = urlsplit(url)
    if (method!='GET' or body is not None or parsed.scheme!='https' or
        parsed.netloc!=HOST or parsed.path not in ALLOWED or parsed.fragment or
        any(k.lower() in ('x-mbx-apikey','authorization') for k in (headers or {}))):
        raise ValueError('Transporte bloqueado: solo GET de mercado Binance Spot DEMO')


def get_json(url, method='GET', headers=None, body=None):
    permit(url,method,headers,body)
    with build_opener(NoRedirect()).open(Request(url,method='GET'),timeout=12) as r:
        return json.load(r)


def preflight():
    report = {}
    for label,path in (
        ('reloj','time'),('mercados','exchangeInfo?symbol=BTCUSDT'),
        ('velas','klines?symbol=BTCUSDT&interval=15m&limit=1')):
        try:
            before = time.time()
            payload = get_json(ORIGIN+'/api/v3/'+path)
            after = time.time()
            ok = (isinstance(payload,dict) and
                  ('serverTime' if label=='reloj' else 'symbols') in payload) if label!='velas' else (
                      isinstance(payload,list) and len(payload)==1 and len(payload[0])>=7)
            report[label] = dict(http=200,ok=ok,rtt_ms=round((after-before)*1000))
            if label=='reloj' and ok:
                offset = round(float(payload['serverTime'])-(before+after)*500)
                report[label].update(desfase_ms=offset,ok=abs(offset)<=5000)
        except HTTPError as e:
            report[label] = dict(http=e.code,ok=False)
        except (URLError,TimeoutError,ValueError,TypeError,OverflowError) as e:
            report[label] = dict(ok=False,error=type(e).__name__)
    return report


def install():
    """Configura CCXT dentro del proceso lanzado por PUDOSKY, con versión fija."""
    global READY
    if READY:
        return
    if version('freqtrade')!='2026.11' or version('ccxt')!='4.5.96':
        raise RuntimeError('Versiones distintas a Freqtrade 2026.11 / CCXT 4.5.96')
    import ccxt
    import ccxt.async_support as async_ccxt
    import ccxt.pro as pro

    def approved_get(url, method='GET', headers=None, body=None):
        try:
            return get_json(url,method,headers,body)
        except HTTPError as e:
            if e.code==429:
                raise ccxt.DDoSProtection('Binance Spot DEMO HTTP 429') from e
            raise ccxt.ExchangeNotAvailable(f'Binance Spot DEMO HTTP {e.code}') from e
        except (URLError,TimeoutError,ValueError,TypeError,OverflowError) as e:
            raise ccxt.ExchangeNotAvailable(str(e)) from e

    original = ccxt.binance
    class SyncDemo(original):
        def fetch(self, url, method='GET', headers=None, body=None):
            return approved_get(url,method,headers,body)

    def async_demo(base):
        class AsyncDemo(base):
            async def fetch(self, url, method='GET', headers=None, body=None):
                return await asyncio.to_thread(approved_get,url,method,headers,body)
        return AsyncDemo

    ccxt.binance = SyncDemo
    async_ccxt.binance = async_demo(async_ccxt.binance)
    pro.binance = async_demo(pro.binance)
    READY = True


def options():
    return {'urls': {'api': {'public': ORIGIN+'/api/v3'}},
            'options': {'fetchCurrencies': False,'fetchMarkets': {'types':['spot']}},
            'has': {'fetchCurrencies': False}}


def assert_config(config):
    exchange = config['exchange']
    if (not READY or config.get('dry_run') is not True or config.get('trading_mode')!='spot' or
        config.get('margin_mode') or config.get('stake_amount')!=10 or config.get('stake_currency')!='USDT' or
        config.get('force_entry_enable') or config.get('position_adjustment_enable') or
        config.get('api_server',{}).get('enabled') or exchange.get('name')!='binance' or
        exchange.get('enable_ws') is not False or exchange.get('demo_trading') or
        any(exchange.get(k) for k in ('key','secret','api_key','apiKey','password'))):
        raise RuntimeError('Configuración fuera de los límites DEMO')
