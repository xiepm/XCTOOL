"""Small synthetic fixtures for the offline derivative mesh check."""
from pathlib import Path
import sys,unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from WorkbenchMeshRepair import repair,extract

def tetra():
    p=np.array([[0.,0.,0.],[.04,0.,0.],[0.,.04,0.],[0.,0.,.04]])
    return p[[[0,1,2],[0,3,1],[1,3,2],[2,3,0]]]

class TestLocalMesh(unittest.TestCase):
    def test_small_patch_preserves_source(self):
        raw=tetra()[1:]
        out,log=repair(raw)
        self.assertTrue(np.array_equal(raw,tetra()[1:]))
        self.assertEqual(log[0][0],'local_patch')
        self.assertEqual(len(out),4)
        self.assertFalse(extract(out)[1])

    def test_split_t_joint(self):
        t=tetra()
        x,y,z=t[0]
        mid=(x+y)/2
        a=np.concatenate([t[1:],np.array([[x,mid,z],[mid,y,z]])])
        out,log=repair(a)
        self.assertEqual(log[0][0],'split_edge')
        self.assertEqual(len(out),6)
        self.assertEqual(log[0][-1],0.)

    def test_refuse_oversize_ambiguous_or_closed(self):
        t=tetra()
        for a in (10*t[1:],np.concatenate([t,t[:1]]),t):
            with self.assertRaises(ValueError):repair(a)
