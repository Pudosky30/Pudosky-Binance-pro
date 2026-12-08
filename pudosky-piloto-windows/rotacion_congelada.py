"""Selección semanal congelada, compartida por ensayo histórico y piloto DEMO."""
from math import isfinite


def elegir(universo, retorno28, retorno7, btc_sobre_sma30, btc28):
    if not all(isfinite(float(retorno28[s])) for s in universo) or not isfinite(float(btc28)):
        return None,'sin_historial'
    lider=max(universo,key=lambda s:retorno28[s])
    if not btc_sobre_sma30:
        return None,'BTC_bajo_SMA30'
    if retorno28[lider]<=0:
        return None,'sin_fuerza_positiva'
    if not isfinite(float(retorno7[lider])):
        return None,'sin_historial'
    if retorno7[lider]<=0 or btc28<=0:
        return None,'efectivo_por_momentum'
    return lider,'comprar'
