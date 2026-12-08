import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

import investigar as model
from SoloHistorico import SoloHistorico


class RotationTests(unittest.TestCase):
    def test_no_future(self):
        t = pd.date_range('2021-01-01',periods=110,tz='UTC')
        data = {s:pd.DataFrame({'close':100.+np.arange(len(t))+i,'quote':1e8},index=t)
                for i,s in enumerate(model.SYMBOLS)}
        decision = t[95]
        before = model.features(data)
        for asset in data.values():
            asset.loc[decision:,'close'] *= .3
            asset.loc[decision:,'quote'] = 0.
        after = model.features(data)
        for a,b in zip(before,after):
            if isinstance(a,pd.Series):
                pd.testing.assert_series_equal(a.loc[:decision],b.loc[:decision])
            else:
                pd.testing.assert_frame_equal(a.loc[:decision],b.loc[:decision])

    def test_hold_and_turnover(self):
        t = pd.date_range('2021-01-01',periods=130,tz='UTC')
        data = {s:pd.DataFrame({'close':100.+np.arange(len(t)),'quote':1e8},index=t)
                for s in model.SYMBOLS}
        info = model.features(data)
        idx = t[-14:]
        original = model.plan(info,idx,'original',1)
        self.assertEqual(len(original),13)
        self.assertTrue(all(s=='BTC' for _,_,s in original))
        nav,tape,_ = model.settle({'BTC':np.full(len(idx),100.)},idx,original,model.COSTS['estres'])
        self.assertAlmostEqual(nav[-1],sum(z['neto'] for z in tape))
        self.assertLess(nav[-1],0.)
        # Rule retention must incur fewer round trips when the selection repeats.
        from unittest.mock import patch
        with patch.object(model,'selections',return_value=('BTC','seleccion')):
            keep = model.plan(info,idx,'retener',1)
        self.assertEqual(keep,[(0,13,'BTC')])

    def test_schedule_and_corrected_p(self):
        t = pd.date_range('2021-05-01',periods=60,tz='UTC')
        from unittest.mock import patch
        with patch.object(model,'selections',return_value=('BTC','seleccion')):
            plans = model.plan(None,t,'original',7)
        self.assertTrue(all(t[i].weekday()==0 and j-i==7 and j<len(t) for i,j,_ in plans))
        np.testing.assert_allclose(model.holm([.04,.001,.02]),[.04,.003,.04])

    def test_no_live_strategy(self):
        from freqtrade.enums import RunMode
        from unittest.mock import patch
        with self.assertRaises(RuntimeError):
            SoloHistorico({'runmode':RunMode.DRY_RUN,'dry_run':True})
        self.assertEqual(json.loads((model.ROOT/'aprobacion.json').read_text())['aprobadas'],[])

    def test_sqlite_dedup_and_namespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = model.Memory(Path(tmp)/'rotacion.sqlite')
            at = pd.Timestamp('2021-01-01',tz='UTC')
            for _ in range(2):
                memory.record('rotacion','original:1',at,'BTC','seleccion')
            self.assertEqual(memory.counts(),[dict(categoria='rotacion',motivo='seleccion',total=1)])


if __name__=='__main__':
    unittest.main(verbosity=2)
