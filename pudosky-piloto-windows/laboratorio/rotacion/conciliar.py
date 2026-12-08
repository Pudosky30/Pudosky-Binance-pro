"""Conciliación de planes, bitácora y operaciones nativas, sin alterar las reglas."""
import argparse
import json
from pathlib import Path
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from investigar import write_csv


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('resultados',type=Path)
    path = parser.parse_args().resultados
    p = json.loads((path/'planes.json').read_bytes())
    native = pd.read_csv(path/'operaciones-freqtrade.csv')
    evidence = pd.read_csv(path/'freqtrade.csv')
    summary = pd.read_csv(path/'final.csv')
    tape = pd.read_csv(path/'operaciones.csv')
    k=['regla','dias','escenario']
    grouped = tape.groupby(k).neto.agg(['size','sum'])
    cleaned = summary.set_index(k).join(grouped).fillna({'size':0,'sum':0})
    np.testing.assert_array_equal(cleaned.operaciones,cleaned['size'])
    np.testing.assert_allclose(cleaned.neto,cleaned['sum'],atol=1e-10)
    assert len(summary)==42 and not summary.aprobada.any()
    report = []
    for row in evidence.itertuples():
        expected = {(r['activo']+'/USDT',r['entrada'],r['salida']) for r in p[row.regla]}
        observed = {(r.mercado,r.entrada,r.salida) for r in
                    native[(native.regla==row.regla) & (native.escenario==row.escenario)].itertuples()}
        entries = {(asset,opened) for asset,opened,_ in expected}
        native_entries = {(asset,opened) for asset,opened,_ in observed}
        simultaneous = {(asset,closed) for asset,_,closed in expected}&entries
        omitted = entries-native_entries
        report.append(dict(regla=row.regla,escenario=row.escenario,programadas=len(expected),
            observadas=len(observed),omitidas=len(omitted),omitidas_con_salida_simultanea=len(omitted&simultaneous),
            omitidas_sin_salida_simultanea=len(omitted-simultaneous),
            entradas_no_programadas=len(native_entries-entries),coinciden_entrada_y_salida=len(expected&observed)))
        assert len(observed)==row.operaciones_freqtrade
        assert len(expected&observed)==row.coinciden
    write_csv(path/'conciliacion-freqtrade.csv',report)
    with closing(sqlite3.connect(path/'memoria-laboratorio.sqlite')) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
        counts = dict(db.execute('SELECT categoria,count(*) FROM registro GROUP BY categoria'))
        assert counts['freqtrade_historico']==42
        # Convert WAL to a self-contained checkpoint for delivery.
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    print(json.dumps(counts,sort_keys=True))


if __name__=='__main__':
    main()
