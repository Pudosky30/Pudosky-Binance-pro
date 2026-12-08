"""Reglas de admisión y riesgo. Los resultados del laboratorio son de solo lectura."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from math import isfinite
from pathlib import Path

STRATEGY = 'compresion_diaria_v1'
RESERVES = (('2026-12-07','2027-01-26'),('2027-02-15','2027-06-07'))
ROOT = Path(__file__).resolve().parent
ROUND_TRIP_FEE = .004
MAX_FRICTION = .0068
MIN_EDGE = .002
BUDGET = 10.
FEE = .001
STAKE = BUDGET/(1+FEE)


def is_reserved(when):
    if when.tzinfo is None:
        raise ValueError('Se requiere hora UTC u offset explícito')
    d = when.astimezone(timezone.utc).date().isoformat()
    return any(a<=d<b for a,b in RESERVES)


@dataclass(frozen=True)
class Approved:
    name: str
    stressed_edge: float


def load_policy(path: Path):
    policy = json.loads(path.read_bytes())
    if set(policy)!={'schema','aprobadas'} or policy['schema']!=1 or not isinstance(policy['aprobadas'],list):
        raise ValueError('Política de admisión inválida')
    if not policy['aprobadas']:
        return None
    [row] = policy['aprobadas']
    if row['id']!=STRATEGY or not row['revisor'].strip():
        raise ValueError('Estrategia incompatible o sin revisión explícita')
    evidence_path = (path.parent/row['evidencia']).resolve()
    if not evidence_path.is_relative_to(path.parent.resolve()):
        raise ValueError('La evidencia debe estar junto a la política')
    raw = evidence_path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=row['sha256']:
        raise ValueError('Cambió la huella de la evidencia')
    evidence = json.loads(raw)
    files = ('mercado.py','politica.py','user_data/strategies/PudoskyInteligente.py','pudosky.py')
    hashes = {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    if evidence['huellas_codigo']!=hashes:
        raise ValueError('La evidencia corresponde a otra política ejecutable')
    start,end = (datetime.fromisoformat(s) for s in evidence['intervalo_independiente'])
    if any(s.tzinfo is None for s in (start,end)) or start>=end or end>datetime.now(timezone.utc):
        raise ValueError('Intervalo de prueba incompatible')
    if any(start<datetime.fromisoformat(b).replace(tzinfo=timezone.utc) and
           end>datetime.fromisoformat(a).replace(tzinfo=timezone.utc) for a,b in RESERVES):
        raise ValueError('La evidencia cruza una reserva protegida')
    if (evidence['id']!=STRATEGY or evidence['modelo']!='freqtrade_dry_run_equivalente_v1' or
        evidence['prueba_independiente'] is not True or evidence['congelada_previamente'] is not True or
        evidence['supero_desarrollo'] is not True):
        raise ValueError('Falta validación independiente de la política ejecutable')
    values = [evidence[k] for k in ('operaciones','pf_base','neto_base','neto_estres',
                                   'comprar_mantener_estres','p_ajustada','limite_neto_estres')]
    if any(type(x) not in (int,float) or not isfinite(x) for x in values):
        raise ValueError('Métricas no verificables')
    n,pf,base,stress,hold,p,edge = values
    if n<200 or pf<=1.3 or base<=0 or stress<=max(0,hold) or not 0<=p<=.05 or edge<MIN_EDGE:
        raise ValueError('La evidencia no supera las condiciones de admisión')
    return Approved(STRATEGY,edge)


def consecutive_pause(closed, now):
    latest = sorted(closed,key=lambda trade:trade.close_date_utc,reverse=True)
    return (len(latest)>=3 and all((t.close_profit_abs or 0)<0 for t in latest[:3]) and
            now-latest[0].close_date_utc<timedelta(hours=24))


def last_close_stale(closed, now, interval, buffer):
    if closed is None:
        return True
    age = now-closed
    return age<timedelta(0) or age>interval+buffer


def expected_edge(approved, spread):
    # El límite bajo estrés se deriva de una prueba independiente. Si el
    # spread observado eleva el escenario, se resta todo el exceso.
    cost = ROUND_TRIP_FEE+spread+.0016
    return approved.stressed_edge-max(0,cost-MAX_FRICTION)
