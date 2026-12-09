from datetime import datetime, timezone
import json
import unittest

from diagnostico_piloto import resumen
from test_exploracion import series, WEEK
from user_data.strategies.RotacionExploratoria import auditar_cierres, closed_prices
from exploracion_rotacion import ASSETS


class Diagnostico(unittest.TestCase):
    def test_dia_del_log_y_limites_de_ventana(self):
        now=datetime(2026,12,8,21,17,tzinfo=timezone.utc)
        row=resumen(now,[],ASSETS)
        self.assertEqual(row['apertura_utc'],'2026-12-14T00:00:00+00:00')
        self.assertEqual(row['apertura_bogota'],'2026-12-13T19:00:00-05:00')
        self.assertEqual(row['cierre_bogota'],'2026-12-13T19:15:00-05:00')
        self.assertEqual({x['motivo'] for x in row['por_mercado'].values()},{'fuera_de_ventana'})
        at_open=datetime.fromisoformat(row['apertura_utc'])
        at_close=datetime.fromisoformat(row['cierre_utc'])
        self.assertTrue(resumen(at_open,[],ASSETS)['ventana_abierta'])
        self.assertFalse(resumen(at_close,[],ASSETS)['ventana_abierta'])

    def test_detalle_mismo_lider_que_el_kernel_y_series_faltantes(self):
        v=series()
        target,rule,rows=auditar_cierres(v,WEEK)
        self.assertEqual((target,rule),closed_prices(v,WEEK))
        self.assertEqual(rows['XTZ/USDT']['motivo'],'lider_seleccionado')
        self.assertEqual(rows['ATOM/USDT']['motivo'],'no_es_lider_28d')
        v['ATOM']=v['ATOM'].drop(28)
        target,rule,rows=auditar_cierres(v,WEEK)
        self.assertIsNone(target)
        self.assertEqual(rows['ATOM/USDT']['motivo'],'velas_no_verificadas')
        self.assertEqual(rows['XTZ/USDT']['series_invalidas'],['ATOM'])

    def test_el_lider_debil_no_se_sustituye_por_el_segundo(self):
        v=series()
        v['XTZ'].loc[29,'close']=235.
        v['XTZ'].loc[22,'close']=240.
        target,rule,rows=auditar_cierres(v,WEEK)
        self.assertIsNone(target)
        self.assertEqual(rule,'efectivo_por_momentum')
        self.assertEqual(rows['XTZ/USDT']['motivo'],'lider_7d_no_positivo')
        self.assertEqual(rows['XLM/USDT']['motivo'],'no_es_lider_28d')

    def test_pulsos_y_reintentos_no_inflan_los_contadores(self):
        t='2026-12-14T00:05:00+00:00'
        def row(category,reason,market=None,details=None):
            return dict(categoria=category,motivo=reason,mercado=market,momento=t,datos=json.dumps(details or {}))
        detail={'por_mercado':{'XTZ/USDT':{'motivo':'lider_seleccionado'}}}
        events=[row('estado_piloto','fuera_de_ventana'),
            row('decision_piloto','efectivo_por_momentum'),row('decision_piloto','comprar',details=detail),
            row('entrada_piloto','liquidacion_pendiente','XTZ/USDT'),
            row('entrada_piloto','importe_fuera_de_limite','XTZ/USDT'),
            row('entrada_piloto','aceptada','XTZ/USDT')]
        d=resumen(datetime.fromisoformat(t),events,ASSETS)
        self.assertEqual(d['evaluaciones_semanales'],1)
        self.assertEqual(d['oportunidades_rechazadas'],1)
        self.assertEqual(d['semanas_en_efectivo_por_regla'],0)


if __name__=='__main__':
    unittest.main()
