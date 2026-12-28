from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
import copy, sys

sys.path.insert(0,str(Path(__file__).parents[1]/'src'))
import WorkbenchMaterial as material
import WorkbenchP4 as p4


class NativeSlotMeshTests(TestCase):
    def profile(self,stage,regions,dense=False):
        ctx=dict(part=Mock(),setup=Mock(),planar_probe=True,dense_stock=dense)
        state={'regions':regions}
        with TemporaryDirectory() as folder, patch.object(material,'run',return_value=dict(
                status='NOT_RUN',operations=[])) as run:
            p4.verify(ctx,[Mock()],Mock(),Path(folder),stage,state)
            self.assertEqual(state[stage]['status'],'NOT_RUN')
            return run.call_args.kwargs['profile']['ipw']

    def test_slot_uses_same_resolution_before_and_after(self):
        base=copy.deepcopy(material.PROFILE)
        for stage in ('original','cleanup'):
            v=self.profile(stage,dict(slots=[dict(diameter=14)]))
            self.assertEqual(v['needle_count'],3200)
            self.assertEqual(v['chordal_tolerance_mm'],.0008)
            self.assertFalse(v['model_refinement'])
        self.assertEqual(material.PROFILE,base)

    def test_do_not_override_other_modes(self):
        self.assertEqual(self.profile('original',dict(slots=[]))['needle_count'],800)
        self.assertEqual(self.profile('original',dict(slots=[1]),dense=True)['needle_count'],4000)
        self.assertEqual(self.profile('cleanup',dict(slots=[1],surfaces=[1,2]))['needle_count'],4000)
        self.assertEqual(self.profile('cleanup',dict(slots=[1],reliefs=[1])),material.relief_profile()['ipw'])
