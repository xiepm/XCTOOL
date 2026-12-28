"""Source-only regression for the two-hole stock reader.

All tags, units and surfaces are generated in memory. The simulated UF calls
describe analytic solids or deliberately inconsistent readbacks, never a CAM
run. No other fixture modules, CAD files, installed libraries or receipts.
"""
import math
import sys
from contextlib import nullcontext
from types import ModuleType, SimpleNamespace as Obj

import pytest

import WorkbenchCsvPilot as pilot


ABS = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
TURN = ((0., 1., 0.), (-1., 0., 0.), (0., 0., 1.))
BOX = (-14.25, 1.75, -6.5, 21.75, 27.75, 3.5)
BORES = ((-7., 9., 1.75), (12., 18., 2.5))
LINE, CIRCLE = 1, 2


class Block:
    """Independent edge/face lists and parametric samples in absolute coordinates."""

    def __init__(self, monkeypatch, seamed=(True, True), bores=BORES, scale=1.):
        nx = self.nx = ModuleType('NXOpen')
        nx.UF = ModuleType('NXOpen.UF')
        monkeypatch.setitem(sys.modules, 'NXOpen', nx)
        monkeypatch.setitem(sys.modules, 'NXOpen.UF', nx.UF)
        nx.UF.UFSession = Obj(GetUFSession=lambda: self)
        nx.BasePart = Obj(Units=Obj(Millimeters='mm', Inches='in'))
        nx.Edge = Obj(EdgeType=Obj(Linear=LINE, Circular=CIRCLE))
        self.Csys = self.Curve = self.Modeling = self.ModlGeneral = self.Obj = self
        self.wcs, self.abs = ABS, ABS
        self.frames, self.deleted = [], []
        self.faults = 0
        self.part = Obj(Tag=1, PartUnits='mm')
        self.box = [t * scale for t in BOX]
        self.stock = Obj(Tag=2, OwningPart=self.part, Name=pilot.MARKER, IsSolidBody=True,
                         IsOccurrence=False, IsBlanked=True, box=self.box)
        self.part.Bodies = [self.stock]
        self.objects = {2: self.stock}
        self.planes, self.walls, self.edges = [], [], []
        self.stock.GetFaces = lambda: list(reversed(self.planes + self.walls))
        self.stock.GetEdges = lambda: list(self.edges)
        for dim in range(3):
            for sign in (-1, 1):
                box = list(self.box)
                box[dim + (3 if sign < 0 else 0)] = box[dim + (3 if sign > 0 else 0)]
                normal = [sign * x for x in ABS[dim]]
                p = self.face(box, 22, box[:3], normal, 0., 1)
                p.normal = normal[:]
                p.uv = [0., 1., 0., 1.]
                self.planes.append(p)
        for i, p in enumerate(self.planes):
            for j, q in enumerate(self.planes[:i]):
                if i // 2 != j // 2:
                    self.edge([p, q], LINE)
        for i, (x, y, radius) in enumerate(bores):
            self.bore(x * scale, y * scale, radius * scale, seamed[i], reverse=bool(i))

    def owned(self):
        item = Obj(Tag=2 + len(self.objects), OwningPart=self.part,
                   IsOccurrence=False, GetBody=lambda: self.stock)
        self.objects[item.Tag] = item
        return item

    def face(self, box, kind, point, axis, radius, sense):
        f = self.owned()
        f.box = box
        f.data = [kind, point, axis, list(box), radius, 0., sense]
        f.edges = []
        f.GetEdges = lambda: list(f.edges)
        return f

    def edge(self, faces, kind, ends=(), length=None):
        e = self.owned()
        self.edges.append(e)
        e.SolidEdgeType, e.length, e.ends = kind, length, list(ends)
        e.neighbors = list(faces)
        e.GetFaces = lambda: list(e.neighbors)
        e.GetLength = lambda: e.length
        e.GetVertices = lambda: [Obj(X=x, Y=y, Z=z) for x, y, z in e.ends]
        for f in faces:
            f.edges.append(e)
        return e

    def bore(self, x, y, r, seamed, reverse):
        z, top = self.box[2], self.box[5]
        axis = -1. if reverse else 1.
        w = self.face([x-r, y-r, z, x+r, y+r, top], 16,
                      [x, y, (z+top)/2.], [0., 0., axis], r, -1)
        self.walls.append(w)
        w.uv = [-.75, math.tau-.75, -2., 2.]
        w.angle = 1.25 if reverse else -.36
        w.reverse = reverse
        w.shift = 0.
        a, b = x + r*math.cos(w.angle), y + r*math.sin(w.angle)
        ends = [(a, b, z), (a, b, top)]
        for i, end in enumerate(ends):
            e = self.edge([w, self.planes[i+4]], CIRCLE, [end, end], math.tau*r)
            # Arc axes are local to each rim. The lower one uses negative Z.
            s = -1. if i == 0 else 1.
            e.matrix = [0., 1., 0., -s, 0., 0., 0., 0., s]
            start = s*(w.angle-math.pi/2.)
            e.arc = Obj(MatrixTag=e.Tag, ArcCenter=[y, -s*x, s*end[2]],
                        Radius=r, StartAngle=start, EndAngle=start+math.tau)
        if seamed:
            line = self.edge([w], LINE, ends[::-1], top-z)
            if reverse:
                line.neighbors.append(w)  # Two uses of one seam on its own wall.

    def AskFaceProps(self, tag, uv):
        f = self.objects[tag]
        if f.data[0] == 22:
            pt = [(f.box[i]+f.box[i+3])/2. for i in range(3)]
            return pt, None, None, None, None, f.normal
        u, v = uv
        h = (v+2.)/4.
        a = f.angle + (-1. if f.reverse else 1.)*(u+.75)
        if f.reverse:
            h = 1.-h
        x, y = f.data[1][:2]
        r = f.data[4]
        pt = [x+r*math.cos(a), y+r*math.sin(a), f.box[2]+h*(f.box[5]-f.box[2])]
        if u > math.pi:
            pt[0] += f.shift
        return pt, None, None, None, None, [-math.cos(a), -math.sin(a), 0.]

    def AskFaceData(self, tag):
        return self.objects[tag].data

    def AskFaceUvMinmax(self, tag):
        return self.objects[tag].uv

    def AskBodyConsistency(self, tag):
        assert tag == self.stock.Tag
        return self.faults, []

    def AskArcData(self, tag):
        return self.objects[tag].arc

    def AskMatrixValues(self, tag):
        return self.objects[tag].matrix

    def AskBoundingBoxExact(self, tag, frame):
        if not frame and self.wcs != ABS:
            return [-99., -98., -97.], self.wcs, [1., 2., 3.]
        if frame:
            assert frame == self.frames[-1] and frame not in self.deleted
        b = self.objects[tag].box
        return b[:3], self.abs, [b[j+3]-b[j] for j in range(3)]

    def CreateMatrix(self, values):
        assert values == [x for row in ABS for x in row]
        return 40

    def CreateTempCsys(self, origin, matrix):
        assert list(origin) == [0., 0., 0.] and matrix == 40
        self.frames.append(100+len(self.frames))
        return self.frames[-1]

    def DeleteObject(self, frame):
        self.deleted.append(frame)

    def read(self, bounds=BOX):
        stock, data = pilot.blank(self.part, self.nx, bounds)
        assert stock is self.stock
        return data


@pytest.mark.parametrize('seamed', [(True, True), (False, True), (True, False), (False, False)])
@pytest.mark.parametrize('rotated', [False, True])
def test_absolute_axes_and_independent_rims(monkeypatch, seamed, rotated):
    b = Block(monkeypatch, seamed)
    if rotated:
        b.wcs = TURN
    data = b.read()
    assert data['bounds'] == list(BOX)
    assert pilot.openings(data) == [dict(center_xy=[x, y], diameter=2*r) for x, y, r in BORES]
    assert b.frames == b.deleted
    assert len(b.frames) == (9 if rotated else 0)


@pytest.mark.parametrize('case', ['tilt', 'sense', 'inverted_plane', 'misplaced_plane',
                                  'wrong_depth', 'unresolved_wcs', 'wrong_extent'])
def test_invalid_reference_or_orientation(monkeypatch, case):
    b = Block(monkeypatch)
    b.wcs = TURN
    w = b.walls[1]
    if case == 'tilt':
        w.data[2] = [2.e-6, 0., -math.sqrt(1.-4.e-12)]
    elif case == 'sense':
        w.data[-1] = 1
    elif case == 'inverted_plane':
        b.planes[4].normal = [0., 0., 1.]
    elif case == 'misplaced_plane':
        b.planes[5].box[5] += 2.e-6
    elif case == 'wrong_depth':
        w.box[2] += 2.e-6
    elif case == 'unresolved_wcs':
        b.abs = TURN
    elif case == 'wrong_extent':
        b.stock.box[0] -= 2.e-6
    else:
        pytest.fail(case)
    with pytest.raises(ValueError):
        b.read()
    assert b.deleted == b.frames and b.frames


@pytest.mark.parametrize('scale', [1./25.4, 25.4, .001, 1000.])
def test_changed_physical_scale_does_not_match_mm_target(monkeypatch, scale):
    b = Block(monkeypatch, scale=scale)
    with pytest.raises(ValueError, match='毛坯外尺寸'):
        b.read()


@pytest.mark.parametrize('second', [(-7., 9., 1.), (-5., 9., 1.), (-4.25, 9., 1.),
                                    (20.75, 12., 1.), (21., 12., 1.)],
                         ids=['coaxial', 'intersecting', 'tangent', 'touch_side', 'open_side'])
def test_separate_axial_openings_required(monkeypatch, second):
    b = Block(monkeypatch, bores=(BORES[0], second))
    with pytest.raises(ValueError, match='预钻孔相交|毛坯底孔'):
        b.read()


@pytest.mark.parametrize('index', [0, 1])
@pytest.mark.parametrize('case', [
    'uv_cut', 'zero_v', 'nonfinite_v', 'split_generator', 'offset_end', 'short_line',
    'nonlinear', 'extra_side', 'other_wall', 'unowned', 'double_id', 'cut_rim',
    'short_rim', 'bad_radius', 'tilted_rim', 'wrong_center', 'bad_end', 'side_rim',
    'no_upper', 'reused_lower',
])
def test_open_or_singular_seam_is_rejected_in_either_hole(monkeypatch, case, index):
    b = Block(monkeypatch)
    w = b.walls[index]
    lo, hi, line = w.edges
    if case == 'uv_cut':
        w.uv[1] -= .001
    elif case == 'zero_v':
        w.uv[-1] = w.uv[-2]
    elif case == 'nonfinite_v':
        w.uv[-1] = math.inf
    elif case == 'split_generator':
        w.shift = .003
    elif case == 'offset_end':
        line.ends[0] = (line.ends[0][0]-.01, *line.ends[0][1:])
    elif case == 'short_line':
        line.length -= .01
    elif case == 'nonlinear':
        line.SolidEdgeType = 3  # unsupported curve
    elif case == 'extra_side':
        line.neighbors = [w, b.planes[0]]
    elif case == 'other_wall':
        line.neighbors = [w, b.walls[1-index]]
    elif case == 'unowned':
        line.IsOccurrence = True
    elif case == 'double_id':
        w.edges.append(line)
    elif case == 'cut_rim':
        hi.arc.EndAngle -= .005
    elif case == 'short_rim':
        lo.length -= .004
    elif case == 'bad_radius':
        lo.arc.Radius += .1
    elif case == 'tilted_rim':
        lo.matrix[6:] = [1., 0., 0.]
    elif case == 'wrong_center':
        hi.arc.ArcCenter[1] += .01
    elif case == 'bad_end':
        hi.ends[0] = lo.ends[0]
    elif case == 'side_rim':
        hi.neighbors = [w, b.planes[2]]
    elif case == 'no_upper':
        b.planes[5].edges.remove(hi)
    elif case == 'reused_lower':
        top = b.planes[5].edges
        top[top.index(hi)] = lo
    else:
        pytest.fail(case)
    with pytest.raises(ValueError):
        b.read()


@pytest.mark.parametrize('seamed', [(True, True), (False, True), (True, False)])
def test_consistency_fault_with_any_seam_is_rejected(monkeypatch, seamed):
    b = Block(monkeypatch, seamed)
    b.faults = 1
    with pytest.raises(ValueError, match='实体或边集合'):
        b.read()


def valid_pair(b):
    assert pilot.openings(b.read()) == [dict(center_xy=[x, y], diameter=2*r) for x, y, r in BORES]


@pytest.mark.parametrize('seamed', [(True, False), (False, False)], ids=['mixed', 'two_plain'])
@pytest.mark.parametrize('case', ['cut_arc', 'not_circle', 'foreign_rim', 'third_neighbor',
                                  'foreign_wall', 'zero_v'])
def test_two_edge_wall_needs_its_own_evidence(monkeypatch, seamed, case):
    b = Block(monkeypatch, seamed)
    valid_pair(b)
    wall = b.walls[1]
    rim = wall.edges[1]
    if case == 'cut_arc':
        rim.arc.EndAngle -= .2
        rim.length -= .2*rim.arc.Radius
        a = wall.angle-.2
        x, y, r = BORES[1]
        rim.ends[1] = (x+r*math.cos(a), y+r*math.sin(a), BOX[5])
    elif case == 'not_circle':
        rim.SolidEdgeType = LINE
    elif case == 'foreign_rim':
        rim.GetBody = lambda: Obj(Tag=999)
    elif case == 'third_neighbor':
        rim.neighbors.append(b.planes[0])
    elif case == 'foreign_wall':
        wall.OwningPart = Obj(Tag=999)
    elif case == 'zero_v':
        wall.uv[-1] = wall.uv[-2]
    else:
        pytest.fail(case)
    with pytest.raises(ValueError):
        b.read()


def test_two_plain_walls_still_require_consistency(monkeypatch):
    b = Block(monkeypatch, (False, False))
    valid_pair(b)
    b.faults = 1
    with pytest.raises(ValueError, match='实体或边集合'):
        b.read()


@pytest.mark.parametrize('unit', ['in', None], ids=['inches', 'unknown'])
def test_unchanged_numbers_without_mm_are_not_mm_evidence(monkeypatch, unit):
    b = Block(monkeypatch)
    valid_pair(b)
    b.part.PartUnits = unit
    with pytest.raises(ValueError, match='部件单位'):
        b.read()


@pytest.mark.parametrize('case', ['truncated_abs', 'singular_arc'])
def test_invalid_basis_cannot_certify_the_same_center(monkeypatch, case):
    b = Block(monkeypatch)
    valid_pair(b)
    if case == 'truncated_abs':
        b.wcs = TURN
        b.abs = ABS[:2]  # The requested ABS response lacks its third direction.
    elif case == 'singular_arc':
        upper = b.walls[1].edges[1]
        x, y, _ = BORES[1]
        # Correct projected center and Z direction, but a null second axis.
        upper.matrix = [x/y, 1., 0., 0., 0., 0., 0., 0., 1.]
    else:
        pytest.fail(case)
    with pytest.raises(ValueError, match='三维基|圆弧坐标基'):
        b.read()
    assert b.frames == b.deleted


@pytest.fixture
def bound(monkeypatch):
    """Exercise the actual re-read in pilot.check, substituting geometry lists only."""
    b = Block(monkeypatch, (True, False))
    target = Obj(Tag=700, Name='target', IsSolidBody=True, IsOccurrence=False,
                 IsBlanked=False, OwningPart=b.part)
    b.part.Bodies.append(target)
    plan = dict(analysis=dict(bounds=list(BOX), units='mm'),
                workbench_binding=dict(prebore=b.read()))
    mill = Obj(PartGeometry=Obj(tags=[target.Tag]),
               BlankGeometry=Obj(tags=[b.stock.Tag], BlankDefinitionType='geometry'))
    b.part.CAMSetup = Obj(CAMGroupCollection=Obj(CreateMillGeomBuilder=lambda wp: wp))
    b.nx.CAM = Obj(GeometryGroup=Obj(BlankDefinitionTypes=Obj(FromGeometry='geometry')))
    cc = ModuleType('complex_cam')
    cc._core = Obj(_builder=nullcontext, _tags=lambda geometry: geometry.tags)
    monkeypatch.setitem(sys.modules, 'complex_cam', cc)

    def check():
        return pilot.check(b.part, b.nx, mill, target, plan)

    assert check() is True
    return b, mill, plan, check


@pytest.mark.parametrize('case', ['wrong_target', 'wrong_blank', 'extra_blank', 'auto_block',
                                  'wrong_center', 'swapped_diameter', 'open_seam', 'missing_cap'])
def test_recheck_uses_retained_binding_and_rereads_surfaces(bound, case):
    b, mill, plan, check = bound
    holes = plan['workbench_binding']['prebore']['holes']
    if case == 'wrong_target':
        mill.PartGeometry.tags = [b.stock.Tag]
    elif case == 'wrong_blank':
        mill.BlankGeometry.tags = list(mill.PartGeometry.tags)
    elif case == 'extra_blank':
        mill.BlankGeometry.tags.append(999)
    elif case == 'auto_block':
        mill.BlankGeometry.BlankDefinitionType = 'auto'
    elif case == 'wrong_center':
        holes[1]['center_xy'][0] += .002
    elif case == 'swapped_diameter':
        holes[1]['diameter'], holes[0]['diameter'] = holes[0]['diameter'], holes[1]['diameter']
    elif case == 'open_seam':
        b.walls[0].shift = .01
    elif case == 'missing_cap':
        b.planes[5].edges.remove(b.walls[1].edges[1])
    else:
        pytest.fail(case)
    with pytest.raises(ValueError):
        check()


@pytest.mark.parametrize('case', ['short_arc', 'other_wall', 'inches'])
def test_same_binding_cannot_substitute_for_reopened_evidence(bound, case):
    b, _, _, check = bound
    opening = b.walls[1].edges[1]
    if case == 'short_arc':
        opening.arc.EndAngle -= .25
        opening.length -= .25*opening.arc.Radius
    elif case == 'other_wall':
        opening.neighbors = [b.walls[0], b.planes[5]]
    elif case == 'inches':
        b.part.PartUnits = 'in'
    else:
        pytest.fail(case)
    with pytest.raises(ValueError, match='整圆|相邻面|部件单位'):
        check()


@pytest.mark.parametrize('unit', ['in', None])
def test_non_mm_plan_is_blocked_before_binding_or_readback(bound, unit):
    b, _, plan, check = bound
    plan['analysis']['units'] = unit
    with pytest.raises(ValueError, match='计划单位'):
        check()
    with pytest.raises(ValueError, match='计划单位'):
        pilot.bind(dict(part=b.part), b.nx, plan)


@pytest.mark.parametrize('case', ['body_fault', 'unit', 'hidden_target', 'owner', 'blank', 'arc'])
def test_refresh_cannot_keep_a_stale_capture(bound, case):
    b, _, plan, _ = bound
    binding = plan['workbench_binding']
    expected = binding.pop('prebore')
    binding['resources'] = dict(hole=dict(sha256=next(iter(pilot.REAR))))
    plan['analysis']['bodies'] = [dict(tag=t.Tag, solid=t.IsSolidBody, blanked=t.IsBlanked)
                                  for t in b.part.Bodies]
    plan['config'] = dict(setup_binding=dict(blank=None))
    pilot.capture(b.part, b.nx, plan)
    assert binding['prebore'] == expected
    if case == 'body_fault':
        b.faults = 1
    elif case == 'unit':
        plan['analysis'].pop('units')
    elif case == 'hidden_target':
        for t in plan['analysis']['bodies']:
            t['blanked'] = not t['blanked']
    elif case == 'owner':
        b.walls[1].GetBody = lambda: b.part.Bodies[-1]
    elif case == 'blank':
        plan['config']['setup_binding']['blank'] = dict(tag=b.stock.Tag)
    elif case == 'arc':
        b.walls[1].edges[0].arc.EndAngle -= .01
    else:
        pytest.fail(case)
    pilot.capture(b.part, b.nx, plan)
    assert 'prebore' not in binding


def test_two_rims_can_have_independent_start_angles(monkeypatch):
    b = Block(monkeypatch, (False, False))
    upper = b.walls[1].edges[1]
    x, y, radius = BORES[1]
    upper.ends = [(x+radius, y, BOX[5])]*2
    upper.arc.StartAngle = -math.pi/2.
    upper.arc.EndAngle = upper.arc.StartAngle + math.tau
    valid_pair(b)


def test_plain_stock_keeps_the_oriented_plane_check(monkeypatch):
    b = Block(monkeypatch, (False, False))
    valid_pair(b)
    b.planes[4].data[-1] = -1
    with pytest.raises(ValueError, match='平面方向'):
        b.read()


@pytest.mark.parametrize('case', ['bounds', 'same_body'])
def test_bind_rejects_inconsistent_plan_before_opening_a_builder(bound, case):
    b, _, plan, _ = bound
    ctx = dict(part=b.part, body=b.part.Bodies[1], setup=Obj(), bounds=list(BOX))
    if case == 'bounds':
        plan['analysis']['bounds'][0] += .005
    else:
        ctx['body'] = b.stock
    with pytest.raises(ValueError, match='毛坯已变更'):
        pilot.bind(ctx, b.nx, plan)


@pytest.mark.parametrize('case', ['missing_vertex', 'open_vertex', 'bad_level', 'missing_arc',
                                  'wrong_center', 'wrong_radius', 'short_length', 'partial_sweep',
                                  'lost_body_edge', 'no_neighbor', 'missing_axis', 'foreign_cap',
                                  'unknown_faults', 'shifted_limit', 'missing_sample'])
def test_two_edge_wall_requires_complete_native_measurements(monkeypatch, case):
    b = Block(monkeypatch, (False, False))
    valid_pair(b)
    wall = b.walls[1]
    rim = wall.edges[0]
    if case == 'missing_vertex':
        rim.ends.pop()
    elif case == 'open_vertex':
        x, y, r = BORES[1]
        rim.ends[0] = (x+r, y, BOX[2])
    elif case == 'bad_level':
        rim.ends = [(x, y, z+.01) for x, y, z in rim.ends]
    elif case == 'missing_arc':
        del rim.arc
    elif case == 'wrong_center':
        rim.arc.ArcCenter[0] += .01
    elif case == 'wrong_radius':
        rim.arc.Radius += .001
    elif case == 'short_length':
        rim.length -= .01
    elif case == 'partial_sweep':
        rim.arc.EndAngle -= .01
    elif case == 'lost_body_edge':
        b.stock.GetEdges = lambda: [e for e in b.edges if e is not rim]
    elif case == 'no_neighbor':
        rim.neighbors = []
    elif case == 'missing_axis':
        rim.matrix = rim.matrix[:6]
    elif case == 'foreign_cap':
        b.planes[4].GetBody = lambda: Obj(Tag=900)
    elif case == 'unknown_faults':
        b.faults = None
    elif case == 'shifted_limit':
        wall.shift = .01
    elif case == 'missing_sample':
        b.AskFaceProps = lambda tag, uv: None
    else:
        pytest.fail(case)
    with pytest.raises(ValueError):
        b.read()
