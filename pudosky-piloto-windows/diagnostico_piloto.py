"""Calendario y lectura informativa de la memoria de rotación."""
from datetime import datetime, timedelta, timezone
import json

WINDOW = timedelta(minutes=15)
BOGOTA = timezone(timedelta(hours=-5))


def lunes(t):
    return t.replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=t.weekday())


def resumen(now, events, activos, paused=False):
    now = now.astimezone(timezone.utc)
    week = lunes(now)
    opened = week <= now < week+WINDOW
    next_open = week if opened else week+timedelta(days=7)
    weeks, cash, rejected, selected = set(), set(), set(), set()
    reasons = {}
    for row in events:
        stamp = datetime.fromisoformat(row['momento']).astimezone(timezone.utc)
        cycle = lunes(stamp)
        category, reason = row['categoria'], row['motivo']
        payload = json.loads(row['datos'])
        if category == 'decision_piloto':
            if reason != 'pausa_manual':
                weeks.add(cycle)
            if reason in ('BTC_bajo_SMA30','sin_fuerza_positiva','efectivo_por_momentum','sin_historial'):
                cash.add(cycle)
            if reason == 'comprar':
                selected.add(cycle)
            if cycle == week and payload.get('por_mercado'):
                reasons = payload['por_mercado']
        elif category == 'entrada_piloto' and reason != 'aceptada':
            rejected.add((cycle,row['mercado']))
            if cycle == week and row['mercado'] in reasons:
                reasons[row['mercado']]['entrada'] = reason
    if not opened or paused:
        why = 'pausa_manual' if paused else 'fuera_de_ventana'
        reasons = {a+'/USDT':{'motivo':why} for a in activos}
    elif not reasons:
        reasons = {a+'/USDT':{'motivo':'evaluacion_sin_detalle'} for a in activos}
    return dict(ventana_abierta=opened,pausado=paused,apertura_utc=next_open.isoformat(),
        cierre_utc=(next_open+WINDOW).isoformat(),apertura_bogota=next_open.astimezone(BOGOTA).isoformat(),
        cierre_bogota=(next_open+WINDOW).astimezone(BOGOTA).isoformat(),
        evaluaciones_semanales=len(weeks),semanas_en_efectivo_por_regla=len(cash-selected),
        oportunidades_rechazadas=len(rejected),por_mercado=reasons)
