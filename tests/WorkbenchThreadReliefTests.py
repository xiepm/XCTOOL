"""Regression controls for the opt-in, immutable M8 workpiece trial."""
import tempfile, unittest, sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import WorkbenchThreadRelief as rel


class RunoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_filename_alone_is_not_permission(self):
        self.assertFalse(rel.allow(Path("regular_part.prt"), object()))
        import types
        from unittest.mock import patch
        mock = types.SimpleNamespace(NXObject=types.SimpleNamespace(AttributeType=types.SimpleNamespace(String=1)))
        with patch.dict(sys.modules, NXOpen=mock):
            part = types.SimpleNamespace(HasUserAttribute=lambda *_: False)
            self.assertFalse(rel.allow(Path("sample_XC_RELIEF_TEST.prt"), part))
            part.HasUserAttribute = lambda *_: True
            part.GetStringUserAttribute = lambda *_: "TRIAL_ONLY_V1"
            self.assertTrue(rel.allow(Path("sample_XC_RELIEF_TEST.prt"), part))
            self.assertFalse(rel.allow(Path("regular_part.prt"), part))

    def test_reimport_checks_real_commands_and_order(self):
        p = self.root / "path.cls"
        word = "TOOL PATH/A,TOOL,T\nPAINT/COLOR,1\n$$ Note\nSPINDL/RPM,3000,CLW\nCYCLE/DRILL,CLEAR,3\nGOTO/1,2,3\nEND-OF-PATH\n"
        def commands(s):
            p.write_bytes(s.encode("ascii"))
            return rel.command_blocks(p)
        self.assertEqual(commands(word), commands(word.replace("PAINT/COLOR,1", "PAINT/COLOR,14")))
        for key in ("3000", "CLEAR,3", "1,2,3"):
            self.assertNotEqual(commands(word), commands(word.replace(key, key+"0")))
        with self.assertRaises(ValueError):
            commands(word+word)
        with self.assertRaises(ValueError):
            commands(word.split("END-OF-PATH")[0])

    def test_both_sides_and_entire_denominator(self):
        (self.root / "samples.json").write_text(json.dumps({"F": [[0]*6]*3}))
        csv = self.root / "targets.csv"
        csv.write_text("source,offset,face,index,out,in\nfine,0.06,F,0,2,1\nfine,0.06,F,1,2,2\nfine,0.06,F,2,2,3\n")
        raw = dict(sample_count=3, offset_mm=.06, mesh_sha256="original", boundary_or_nonmanifold_edges=9,
                   faces={"F": dict(count=3, stock=[0], missing=[0])})
        r = rel.corrected(self.root, self.root, raw, "fine")
        self.assertEqual(r["residual"], [["F", 0, "out"], ["F", 1, "in"]])
        self.assertEqual(r["missing"], [["F", 0, "in"]])
        self.assertEqual(r["boundary"], [["F", 2, "in"]])
        self.assertEqual(r["irregular"], 9)
        csv.write_text(csv.read_text().replace("0.06,F,2,", "0.06,F,1,"))
        with self.assertRaises(ValueError):
            rel.corrected(self.root, self.root, raw, "fine")

    def test_exact_split_preserves_surface_and_original_vertices(self):
        import numpy as np
        import WorkbenchMeshRepair as mm, WorkbenchReliefRepair as rr
        pts = np.array([[0,0,0],[.25,0,0],[0,.25,0],[0,0,.25],[.125,0,0]],dtype=float)
        raw = pts[[[0,2,1],[0,4,3],[4,1,3],[1,2,3],[2,0,3]]]
        frozen = raw.copy()
        ids,edges = mm.extract(raw)
        self.assertEqual(len(edges),3)
        healed,note = rr.patch(raw,ids,edges)
        self.assertTrue(np.array_equal(raw,frozen))
        self.assertFalse(mm.extract(healed)[1])
        self.assertLess(note["probe_before_mm"],1.e-10)
        self.assertLess(note["probe_after_mm"],1.e-10)
        self.assertEqual(len(healed),6)
        raw = raw * 10
        with self.assertRaises(ValueError):
            rr.patch(raw,*mm.extract(raw))

    def test_collinear_facet_can_have_no_open_edges(self):
        import numpy as np
        import WorkbenchMeshRepair as mm, WorkbenchReliefRepair as rr
        # One midpoint on the edge is hidden by a collinear triangular face.
        v = np.array([[0,0,0],[.25,0,0],[0,.25,0],[0,0,.25],[.125,0,0]],dtype=float)
        a = v[[[0,2,1],[0,4,3],[4,1,3],[1,2,3],[2,0,3],[0,1,4]]]
        ids, edges = mm.extract(a)
        self.assertFalse(edges)
        fixed, note = rr.patch(a, ids, edges)
        self.assertFalse(mm.extract(fixed)[1])
        normals = np.cross(fixed[:,1]-fixed[:,0], fixed[:,2]-fixed[:,0])
        self.assertTrue(np.all(np.any(normals,axis=1)))
        self.assertLess(note["probe_before_mm"],1e-10)
        self.assertEqual(note["removed"],2)

    def test_roundtrip_rejects_changed_or_unchecked_mesh(self):
        import struct
        import WorkbenchReliefFacet as facet
        p = self.root / "IPW_REPAIRED.ply"
        p.write_bytes(b"ply\nformat binary_little_endian 1.0\ncomment trial\nelement vertex 4\n"
                      b"property double x\nproperty double y\nproperty double z\nelement face 4\n"
                      b"property list uchar int vertex_indices\nend_header\n"
                      +struct.pack("<12d",0,0,0,.25,0,0,0,.25,0,0,0,.25)
                      +b"".join(struct.pack("<Biii",3,*t) for t in [(0,2,1),(0,1,3),(1,2,3),(2,0,3)]))
        digest=facet.digest(p)
        row=dict(points=3,mesh_sha256=digest,boundary=[],residual=[],missing=[],irregular=0)
        meta=dict(production_release=False,topology_edges=0,within_sample_limit=True,
                  comparison=row,fine=row,file_sha256=digest)
        log=self.root / "audit.json"
        log.write_text(json.dumps(meta))
        self.assertEqual(len(facet.read_mesh(self.root)[1]),4*13)
        for item in (dict(production_release=True),dict(topology_edges=2),
                     dict(within_sample_limit=False),dict(fine=dict(row,residual=[1]))):
            log.write_text(json.dumps(dict(meta,**item)))
            with self.assertRaises(ValueError):
                facet.read_mesh(self.root)
        log.write_text(json.dumps(meta))
        p.write_bytes(p.read_bytes()+b"x")
        with self.assertRaises(ValueError):
            facet.read_mesh(self.root)

    def test_full_native_check_requires_tool_and_distinct_fixture(self):
        import WorkbenchP4Audit as audit
        g=dict(completed=True,native_status="Checked",gouges=0,holder_collisions=0,
               diagnostics=dict(execution_observed=True,codes=[]),
               check_scope=dict(parametric_tool=True,holder_requested=True))
        q=dict(source="VERIFY_882132",passed=True,matched=True,part_tags=[5],guard_tags=[7],gouge=g)
        self.assertTrue(audit._verified_entry(q["source"],q))
        for delta in (dict(guard_tags=[]),dict(guard_tags=[5]),dict(matched=False),
                      dict(gouge=dict(g,gouges=1)),dict(gouge=dict(g,holder_collisions=1))):
            self.assertFalse(audit._verified_entry(q["source"],dict(q,**delta)))

if __name__=="__main__":
    unittest.main()
