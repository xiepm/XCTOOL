"""Geometry, scope and evidence checks. No NX session required."""
import json
import hashlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as S
from unittest.mock import Mock

WB=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(WB/'src'))
import WorkbenchPlanarFan as fan
import WorkbenchPlanarCheck as check


def mesh(chains,pt=(.001,0.,0.)):
    items=[]
    for face,loop in enumerate(chains,8):
        for a,b in zip(loop,loop[1:]):
            items.append([len(items)+1,face,22,*pt,*a,*b])
    return items


LEFT=(0.,0.,0.)
RIGHT=(2.,0.,0.)
TOP=[LEFT,(0.,1.,0.),(2.,1.,0.),RIGHT]
SIDE=[RIGHT,(2.,0.,1.),(0.,0.,1.),LEFT]


class QualityTests(unittest.TestCase):
    def test_native_mm_scaling(self):
        import math
        for x in (0.,18.000000000000004,-18.000000000000004,81.328125,35.,121.66787682945855):
            encoded=check._uf_coordinate(x)
            self.assertEqual(encoded*.001*1000.,x)
            self.assertLessEqual(abs(encoded-x),math.ulp(x))
        for x in (float('nan'),float('inf'),float('-inf'),18.):
            with self.assertRaises(ValueError):check._uf_coordinate(x)

    def test_common_straight_line(self):
        items=mesh((TOP,SIDE))
        pts,log=fan.optimize(items,3.)
        self.assertFalse(log['remaining'])
        change,=log['changes']
        self.assertEqual(change['owners'],[8,9])
        self.assertSetEqual(set(change['ends']),{LEFT,RIGHT})
        self.assertEqual(change['double_area'],['-4','4'])
        self.assertEqual(change['new'][1:],(0.,0.))
        self.assertTrue(0.<change['new'][0]<2.)
        for k in pts:
            self.assertEqual(change['new'],pts[k][0])
            self.assertEqual(items[k-1][6:],[x for p in pts[k][1:] for x in p])
        self.assertGreater(log['worst'],.0001)
        self.assertEqual(fan.optimize(items,3.),(pts,log))

    def test_interior(self):
        ring=TOP+[LEFT]
        _,log=fan.optimize(mesh([ring],(1.,.0001,0.)),2.)
        self.assertFalse(log['remaining'])
        edit,=log['changes']
        self.assertEqual(edit['normal'],2)
        self.assertEqual(edit['double_area'],'-4')
        self.assertEqual(edit['new'][2],0.)

    def test_open_or_nonmanifold(self):
        for rings in [[TOP],[TOP,SIDE[::-1]],[TOP,SIDE,SIDE],[TOP,SIDE[1:]]]:
            with self.subTest(rings=rings):
                _,log=fan.optimize(mesh(rings),2.)
                self.assertTrue(log['remaining'])
                self.assertFalse(log['changes'])

    def test_analytic_cylinder_is_not_planar(self):
        items=mesh([TOP,SIDE])
        items[3][2]=16
        _,log=fan.optimize(items,2.)
        self.assertFalse(log['changes'])
        self.assertTrue(log['remaining'])

    def test_nonplanar_even_with_plane_tag(self):
        items=mesh([TOP,SIDE])
        items[0][-1]=1.e-14
        _,log=fan.optimize(items,2.)
        self.assertFalse(log['changes'])
        self.assertTrue(log['remaining'])

    def test_reject_malformed(self):
        items=mesh([TOP,SIDE])
        for bad,width in [([],3.),(items,0.),(items,float('nan')),(items+items,1.),
                         (mesh([TOP],LEFT),1.),(mesh([TOP],(float('nan'),0.,0.)),1.)]:
            with self.assertRaises(ValueError):
                fan.optimize(bad,width)



    def test_interior_uses_verified_analytic_plane(self):
        loop=TOP+[LEFT]
        loop[2]=(2.,1.,1.e-14)
        data=mesh([loop],(1.,.00012,0.))
        self.assertTrue(fan.optimize(data,2.)[1]['remaining'])
        table,qa=fan.optimize(data,2.,plane_data={8:(LEFT,(0.,0.,1.))})
        self.assertFalse(qa['remaining'])
        edit,=qa['changes']
        self.assertEqual(edit['double_area'],'-4')
        self.assertLessEqual(edit['axis_error_mm'],1.e-12)
        for j,row in enumerate(data,1):
            self.assertEqual(tuple(row[6:9]),table[j][1])
            self.assertEqual(tuple(row[9:]),table[j][2])
        for bad in [(LEFT,(0.,0.,0.)),(LEFT,(0.,0.,1.001)),((0.,0.,1.e-10),(0.,0.,1.)),
                    (LEFT,(1.,0.,0.)),(LEFT,(float('nan'),0.,0.))]:
            self.assertTrue(fan.optimize(data,2.,plane_data={8:bad})[1]['remaining'])

    def test_off_plane_open_and_nonplanar_stars_stay_fixed(self):
        loop=TOP+[LEFT]
        loop[2]=(2.,1.,2.e-12)
        data=mesh([loop],(1.,.00012,0.))
        for bad in [data,data[1:],data+[data[0].copy()]]:
            if len(bad)>len(data):bad[-1][0]=7
            _,qa=fan.optimize(bad,2.,plane_data={8:(LEFT,(0.,0.,1.))})
            self.assertTrue(qa['remaining'])
            self.assertFalse(qa['changes'])
        data[0][2]=16
        self.assertFalse(fan.optimize(data,2.,plane_data={8:(LEFT,(0.,0.,1.))})[1]['changes'])

    def test_two_interior_points_oblique_wall(self):
        # Local star pair from the tilted-hole qualification case.
        vertices=[       (186.39999999999995, 30.8, 36.666666666666664),
        (189.59999999999997, 33.2, 36.666666666666664),
        (188.07862857142857, 32.058971428571425, 33.0),
        (186.39999999999998, 30.799999999999976, 33.0),
        (184.4193846153847, 29.314538461538525, 33.0),
        (183.2, 28.4, 36.666666666666664),
        (189.59999999999997, 33.2, 40.33333333333333),
        (183.2, 28.4, 38.50000000000001),
        (186.39999999999995, 30.8, 40.33333333333333),
        (186.41509433962258, 30.811320754716938, 44.00000000000001),
        (188.53333333333333, 32.4, 44.00000000000001),
        (186.39999999999998, 30.799999999999976, 44.00000000000001),
        (183.2, 28.4, 40.33333333333333),
        (184.00000000000003, 29.00000000000001, 44.00000000000001)]
        triangles=[       (0, 1, 2),
        (0, 3, 4),
        (4, 5, 0),
        (6, 1, 0),
        (0, 5, 7),
        (7, 8, 0),
        (8, 9, 10),
        (10, 6, 8),
        (8, 11, 9),
        (8, 12, 13),
        (13, 11, 8),
        (7, 12, 8),
        (0, 8, 6),
        (2, 3, 0)]
        data=[[j,8,22,*(x for i in ids for x in vertices[i])]for j,ids in enumerate(triangles)]
        plane={8:((184.,29.,44.),(-.6,.8,0.))}
        self.assertTrue(fan.optimize(data,5.7019)[1]['remaining'])
        table,qa=fan.optimize(data,5.7019,plane_data=plane)
        self.assertEqual(len(qa['changes']),2)
        self.assertFalse(qa['remaining'])
        self.assertGreater(qa['worst'],.0001001)
        self.assertEqual({x['old'] for x in qa['changes']},{vertices[0],vertices[8]})
        for x in qa['changes']:
            self.assertLessEqual(x['axis_error_mm'],1.e-12)
            self.assertEqual(x['normal'],1)
        for j,tri in enumerate(triangles):
            for i,vi in enumerate(tri):
                if vi not in [0,8]:
                    self.assertEqual(table[j][i],vertices[vi])
        # Both stars must succeed together, no partial relocation.
        _,rejected=fan.optimize(data,4.4,plane_data=plane)
        self.assertTrue(rejected['remaining'])
        self.assertFalse(rejected['changes'])



    def test_boundary_grid_split_preserves_entire_chord(self):
        data,face,point=self.rim()
        table,test=fan.optimize(data,14.15,rim_data=(face,.00805,.00483))
        self.assertEqual(test['remaining'],[])
        c,=test['changes']
        self.assertLessEqual(c['max_line_error_mm'],1.e-12)
        self.assertGreater(c['after'],.000102)
        self.assertLessEqual(c['rim_deviation_mm'],.00483)
        self.assertLessEqual(c['chord_sag_mm'],.00805)
        self.assertLessEqual(c['shift_mm'],.005*c['radius_mm'])
        self.assertEqual(c['old'],point)
        for row in data:
            for i in range(3):
                q=tuple(row[3+3*i:6+3*i])
                self.assertEqual(table[row[0]][i],q if q!=point else c['new'])
        self.assertTrue(fan.optimize(data,14.15)[1]['remaining'])

    def test_wrong_chord_or_model_stays_rejected(self):
        data,model,point=self.rim()
        wall=next(ft for ft,q in model.items()if q[2]>0)
        base,axis,r=model[wall]
        for origin,vec,radius in [(base,axis,r+.00001),(base,(1.,0.,0.),r),((0.,131.,28.),axis,r)]:
            labels={**model,wall:(origin,vec,radius)}
            _,report=fan.optimize(data,14.15,rim_data=(labels,.00805,.00483))
            self.assertFalse(report['changes'])
        for s,c in [(.007,.00483),(.00805,.0038)]:
            self.assertTrue(fan.optimize(data,14.15,rim_data=(model,s,c))[1]['remaining'])
        for variant in ('broken','arc','wall','tilt','shape'):
            copy=[list(q)for q in data]
            if variant=='broken':copy.pop(0)
            if variant=='arc':
                for row in copy:
                    for ix in (3,6,9):
                        if tuple(row[ix:ix+3])==point:row[ix]+=.000001
            if variant=='wall':copy[0][2]=17
            if variant=='tilt':copy[0][3]+=.00001
            if variant=='shape':copy[0][3:6],copy[0][6:9]=copy[0][6:9],copy[0][3:6]
            self.assertFalse(fan.optimize(copy,14.15,rim_data=(model,.00805,.00483))[1]['changes'])

    @staticmethod
    def rim():
        # Six facets surrounding a grid subdivision in the channel case.
        return [[8797, 39751, 16, 9.500867535615608, 121.1268091381575, 28.5, 9.500867535615608, 121.1268091381575, 35.0, 9.999999999999982, 121.69923843503373, 35.0],
                [8798, 39751, 16, 9.999999999999982, 121.69923843503373, 35.0, 10.084246779157455, 121.7958567237613, 28.5, 9.500867535615608, 121.1268091381575, 28.5],
                [8850, 39751, 16, 9.999999999999982, 121.69923843503373, 35.0, 10.084246779157455, 121.7958567237613, 35.0, 10.084246779157455, 121.7958567237613, 28.5],
                [9105, 39777, 22, 20.0, 120.00000000000003, 35.0, 10.084246779157455, 121.7958567237613, 35.0, 9.999999999999982, 121.69923843503373, 35.0],
                [9112, 39777, 22, 9.99999999999998, 120.00000000000003, 35.0, 9.999999999999982, 121.69923843503373, 35.0, 9.500867535615608, 121.1268091381575, 35.0],
                [9205, 39777, 22, 9.999999999999982, 121.69923843503373, 35.0, 9.99999999999998, 120.00000000000003, 35.0, 20.0, 120.00000000000003, 35.0]],{39751: ((0.0, 130.0, 28.5), (0.0, 0.0, -1.0), 13.000000000000002), 39777: ((0.0, 0.0, 35.0), (0.0, 0.0, 1.0), 0.0)},(9.999999999999982, 121.69923843503373, 35.0)


class ScopeTests(unittest.TestCase):
    def row(self):
        return dict(kind='right_angle_v_slot',rule='XC-right_angle_v_slot',axis=[0.,0.,1.],
            native=[dict(stage=dict(template='ms_cam_frame',subtype=k,native_sha256=check._SOURCE))
                    for k in ['PLANAR_PROFILE','CONTOUR_PROFILE']])

    def test_policy(self):
        row=self.row()
        stage=row['native'][0]['stage']
        self.assertTrue(check.policy(row,stage))
        self.assertFalse(check.policy(dict(row,axis=[1.,0.,0.]),stage))
        self.assertFalse(check.policy(dict(row,native=row['native'][:1]),stage))
        self.assertFalse(check.policy(row,dict(stage,native_sha256='1'*64)))
        row['native'][1]['stage']['template']='other'
        self.assertFalse(check.policy(row,stage))

    def test_wall_must_be_exact_template_sequence(self):
        row=dict(kind='closed_pocket',rule='XC-closed_pocket',axis=[0.,0.,1.],
            native=[dict(stage=dict(template='ms_cam_frame',subtype=k,native_sha256=check._SOURCE))
                for k in ('CAVITY_ROUGH','REST_MILLING','FINISH_WALLS','PLANAR_FLOOR')])
        wall=row['native'][2]['stage']
        self.assertEqual([check.policy(row,a['stage']) for a in row['native']],[False,False,True,False])
        self.assertFalse(check.policy(dict(row,axis=[0.,1.,0.]),wall))
        self.assertFalse(check.policy(dict(row,native=row['native'][1:]),wall))
        self.assertFalse(check.policy(dict(row,rule='generic'),wall))
        self.assertFalse(check.policy(row,dict(wall,native_sha256='0'*64)))
        row['native'][3]['stage']['native_sha256']='1'*64
        self.assertFalse(check.policy(row,wall))

    def test_only_first_qualified_group_can_be_refined(self):
        row=self.row()
        previous=self.row()
        previous['native'][0]['attempts']=[dict(retained=True,planar_trial={'readback':True})]
        ctx=dict(fan_prior_models=[],fan_eligible=[row,previous])
        op=type('PlanarMilling',(),{})()
        nx=S(Session=S(GetSession=lambda:S(IsBatch=True)))
        self.assertIsNone(check.eligibility(ctx,nx,row,dict(stage=row['native'][0]['stage']),op))

    def test_existing_mesh_or_no_snapshot(self):
        row=self.row()
        op=type('PlanarMilling',(),{})()
        nx=S(Session=S(GetSession=lambda:S(IsBatch=True)))
        for ctx in [{},{'fan_prior_models':[22]}]:
            with check.prepared(ctx,nx,row,dict(stage=row['native'][0]['stage']),op,None)as info:
                self.assertIsNone(info)

    def test_status_must_match_on_every_retained_primary(self):
        data=dict(gouges=0,holder_collisions=0,native_status='1')
        trials=[dict(name='A',planar_fan={'readback':True},gouge=data,retained=True),
                dict(name='B',gouge=data,retained=True),dict(name='invalid')]
        record=dict(rows=[dict(native=[dict(attempts=trials)])])
        def make(k):
            return S(GougeCheckResults=S(GougeCheckStatus=k,NumberGouges=0,NumberHolderCollisions=0,Dispose=Mock()))
        check.require_status(record,{'A':make(1),'B':make(1)})
        stale=make(0)
        with self.assertRaisesRegex(ValueError,'B'):
            check.require_status(record,{'A':make(1),'B':stale})
        stale.GougeCheckResults.Dispose.assert_called_once()

    def test_missing_repeat_is_not_a_checked_path(self):
        record=dict(rows=[dict(native=[dict(attempts=[dict(retained=True,planar_trial={'readback':True})])])])
        with self.assertRaises(ValueError):
            check.require_status(record,{})

    def test_repeated_check_cannot_weaken_scope(self):
        raw='- 3 total number of triangles\n- 0 degenerated triangles'
        g=dict(gouges=0,holder_collisions=0,native_status='1',completed=True,
               check_scope=dict(holder_requested=True),stock_policy=dict(mode='operation_stock'),
               diagnostics=dict(codes=[],raw_text=raw,execution_observed=True))
        self.assertTrue(check.compare_checks(g,g))
        for o in [dict(completed=False),dict(check_scope=dict(holder_requested=False)),
                  dict(gouges=1),dict(diagnostics=dict(g['diagnostics'],codes=['FEATURE_BOX_FAILED'])),
                  dict(diagnostics=dict(g['diagnostics'],raw_text=raw.replace('3','4')))]:
            self.assertFalse(check.compare_checks(g,dict(g,**o)))

    def test_receipt_cannot_escape(self):
        with self.assertRaises(ValueError):
            check.verify_evidence(None,dict(name='SRC_002_01',planar_fan=dict(evidence='../evil.json')))

    def test_evidence_checks_real_log(self):
        raw='- 3 total number of triangles\n- 0 degenerated triangles'
        sha=lambda b:hashlib.sha256(b).hexdigest()
        data=dict(gouges=0,holder_collisions=0,native_status='1',diagnostics=dict(codes=[],raw_text=raw))
        with TemporaryDirectory()as folder:
            dest=Path(folder)/'SRC_001_01_fan_2.json'
            dest.with_suffix('.cls').write_bytes(b'abcd')
            link=dict(readback=True,defaults_restored=True,same_mesh_count=True,evidence=dest.name)
            note=dict(link,transient=False,cache='retained_checked_batch_mesh',clsf_sha256=sha(b'abcd'),
                      prior_models_at_start=[],status_persisted=True,path_valid=True,same_clsf=True,operation='SRC_001_01',
                      export_sha256=sha(b'abcd'),proposal=dict(remaining=[],changes=[1]),n=3,counts=[3,0],codes=[],
                      after_restore=dict(status='1',gouges=0,holder_collisions=0))
            dest.write_text(json.dumps(note),'utf8')
            link['sha256']=sha(dest.read_bytes())
            entry=dict(name='SRC_001_01',planar_fan=link,clsf_sha256=sha(b'abcd'),gouge=data)
            check.verify_evidence(dest.parent,entry)
            data['diagnostics']['raw_text']=raw.replace('3','4')
            with self.assertRaises(ValueError):
                check.verify_evidence(dest.parent,entry)
            data['diagnostics']['raw_text']=raw
            dest.with_suffix('.cls').write_bytes(b'mismatch')
            with self.assertRaises(ValueError):
                check.verify_evidence(dest.parent,entry)



class SlotSeedTests(unittest.TestCase):
    def setUp(self):
        self.row=dict(kind='through_slot',rule='XC-through_slot',axis=[0.,0.,1.],face_tags=list(range(8)))
        self.stage=dict(subtype='PLANAR_PROFILE',template='ms_cam_frame',native_sha256=check._SOURCE)
        pts=[(2.,2.),(2.,7.),(9.,2.),(9.,7.)]
        boxes=[(0,0,2,2),(0,7,2,9),(9,0,11,2),(9,7,11,9),
               (0,2,0,7),(11,2,11,7),(2,0,9,0),(2,9,9,9)]
        self.faces={i:dict(uf_type=16 if i<4 else 22,point=pts[i] if i<4 else None,radius=2.,
            bounds=[x,y,0.,X,Y,4.],direction=[0.,0.,-1.],sense=-1)
            for i,(x,y,X,Y)in enumerate(boxes)}

    def test_invariant_seed_even_if_tags_shuffled(self):
        import WorkbenchOriginal as op
        import itertools
        for tagorder in itertools.permutations(range(4)):
            row=dict(self.row,face_tags=[6,*tagorder,4,5,7])
            self.assertEqual(op._rounded_slot_seed(row,self.stage,self.faces),2)
        new={20-k:v for k,v in self.faces.items()}
        self.assertEqual(op._rounded_slot_seed(dict(self.row,face_tags=list(new)),self.stage,new),18)

    def test_different_radius_tilt_or_template_not_eligible(self):
        import WorkbenchOriginal as op
        for changed in [dict(radius=2.3),dict(uf_type=17),dict(direction=[1.,0.,0.]),
                        dict(sense=1),dict(bounds=[0.,0.,1.,2.,2.,4.])]:
            fresh=dict(self.faces);fresh[0]=dict(fresh[0],**changed)
            self.assertIsNone(op._rounded_slot_seed(self.row,self.stage,fresh))
        for stage in [dict(self.stage,subtype='PLANAR_MILL'),dict(self.stage,native_sha256='a'*64)]:
            self.assertIsNone(op._rounded_slot_seed(self.row,stage,self.faces))
        self.assertIsNone(op._rounded_slot_seed(dict(self.row,axis=[1.,0.,0.]),self.stage,self.faces))

    def test_channel_sequence_and_limits(self):
        def recipe(kind,ops):
            return dict(kind=kind,rule='XC-'+kind,axis=[0.,0.,1.],native=[dict(stage=dict(
                template='ms_cam_frame',native_sha256=check._SOURCE,subtype=sub))for sub in ops])
        tee=recipe('t_slot',['PLANAR_MILL','CONTOUR_PROFILE','FINISH_WALLS'])
        end=recipe('open_notch',['PLANAR_MILL','FINISH_WALLS','PLANAR_FLOOR'])
        self.assertFalse(check.channel_family([tee,end]))
        self.assertTrue(check.channel_family([tee,end,dict(kind='round_bottom_channel')]))
        self.assertEqual([check.channel(tee,e['stage'])for e in tee['native']],[True,False,False])
        self.assertEqual([check.channel(end,e['stage'])for e in end['native']],[True,True,False])
        tee['native'][1]['stage']['native_sha256']='f'*64
        self.assertFalse(check.channel(tee,tee['native'][0]['stage']))

class CurvedSlotMeshTests(unittest.TestCase):
    @staticmethod
    def feature(kind):
        stages=['PLANAR_MILL','PLANAR_PROFILE']
        if kind=='curved_blind_slot':stages+=['PLANAR_FLOOR']
        return dict(kind=kind,rule='XC-'+kind,axis=[0.,0.,1.],native=[dict(attempts=[],stage=dict(
                    subtype=s,template='ms_cam_frame',native_sha256=check._SOURCE))for s in stages])

    def test_slot_group_scope_and_native_hash(self):
        a,b=map(self.feature,('curved_through_slot','curved_blind_slot'))
        self.assertTrue(check.arc_family([a,b]))
        for r in (a,b):
            self.assertFalse(check.arc_family([r]))
            self.assertTrue(all(check.arc(r,s['stage'])for s in r['native']))
        self.assertFalse(check.arc_family([a,b,dict(kind='other')]))
        stage=b['native'][-1]['stage']
        for k,v in [('template','hole_making'),('subtype','other'),('native_sha256','d'*64)]:
            self.assertFalse(check.arc(b,dict(stage,**{k:v})))
        self.assertFalse(check.arc(dict(b,axis=[1.,0.,0.]),stage))
        self.assertFalse(check.arc(dict(b,native=b['native'][:-1]),stage))
        b['native'][0]['stage']['native_sha256']='c'*64
        self.assertFalse(check.arc(b,stage))

    def test_tighter_previous_recipe_and_cache_rejected(self):
        a,b=map(self.feature,('curved_through_slot','curved_blind_slot'))
        nx=S(Session=S(GetSession=lambda:S(IsBatch=True)),BasePart=S(Units=S(Millimeters='mm')))
        cls=type('PlanarMilling',(),{})
        builder=Mock();pair=builder.CutParameters.Tolerances
        pair.Value0=pair.Value1=.005
        ctx=dict(arc_family=True,fan_prior_models=[],fan_eligible=[a,b],part=S(PartUnits='mm'),
                 setup=S(CAMOperationCollection=S(CreateBuilder=lambda op:builder)),cfg={'tolerance':.01})
        stage=b['native'][-1]
        self.assertEqual(.005,check.eligibility(ctx,nx,b,stage,cls()))
        pair.Value0=.00485
        self.assertIsNone(check.eligibility(ctx,nx,b,stage,cls()))
        pair.Value0=.005
        for k,v in [('fan_prior_models',[35]),('arc_family',False)]:
            self.assertIsNone(check.eligibility(dict(ctx,**{k:v}),nx,b,stage,cls()))
        a['native'][0]['attempts'].append(dict(retained=True,planar_trial={'readback':True}))
        self.assertEqual(.005,check.eligibility(ctx,nx,b,stage,cls()))
        a['native'][1]['stage']['native_sha256']='d'*64
        self.assertIsNone(check.eligibility(ctx,nx,b,stage,cls()))
        self.assertEqual(builder.Destroy.call_count,3)

class ConicalRimTests(unittest.TestCase):
    def fixture(self):
        return [[3511, 39412, 17, 261.7799061960828, 32.779906196082756, 7.999999999999995, 261.41578169626433, 33.125447444283225, 7.999999999999995, 260.5515320517068, 32.00000000000001, 0.0],
                [3512, 39412, 17, 261.41578169626433, 33.125447444283225, 7.999999999999995, 260.4711267225813, 32.076301808315165, 0.0, 260.5515320517068, 32.00000000000001, 0.0],
                [3727, 39412, 17, 260.5515320517068, 32.00000000000001, 0.0, 260.7816377991136, 31.78163779911354, 0.0, 261.7799061960828, 32.779906196082756, 7.999999999999995],
                [4795, 39450, 22, 262.5641025641026, 40.0, 0.0, 262.5641025641026, 32.0, 0.0, 260.5515320517068, 32.00000000000001, 0.0],
                [4799, 39450, 22, 260.5515320517068, 32.00000000000001, 0.0, 260.4711267225813, 32.076301808315165, 0.0, 262.5641025641026, 40.0, 0.0],
                [4901, 39450, 22, 260.7816377991136, 31.78163779911354, 0.0, 260.5515320517068, 32.00000000000001, 0.0, 262.5641025641026, 32.0, 0.0]],{39450: [[160.0, 60.0, 0.0], [-0.0, -0.0, -1.0], 0.0], 39412: [[255.0, 26.000000000000004, 16.0], [0.0, 0.0, -1.0], 11.0, 0.1746721990082397]}

    def run_mesh(self,mesh,model):
        return fan.optimize(mesh,11.756485000000001,rim_data=(model,.004813242,.0028879452))

    def test_exact_conical_strip(self):
        mesh,model=self.fixture()
        table,log=self.run_mesh(mesh,model)
        self.assertFalse(log['remaining'])
        edge,=log['changes']
        self.assertLess(edge['other_chord_sag_mm'],.004813242)
        self.assertLess(edge['rim_deviation_mm'],.0028879452)
        self.assertLess(edge['max_line_error_mm'],1.e-12)
        self.assertEqual(edge['generator_height_mm'],max(row[i] for row in mesh for i in (5,8,11))-edge['old'][2])
        self.assertGreater(log['worst'],.0001)
        self.assertEqual((table,log),self.run_mesh(mesh,model))

    def test_other_generatrix_or_unverified_angle(self):
        from copy import deepcopy
        for idx in range(4):
            mesh,model=deepcopy(self.fixture())
            if idx==0:model[39412][3]=0.
            elif idx==1:model[39412][3]*=.999
            elif idx==2:model[39412][1][0]=.0001
            else:model[39412][0][0]+=.001
            self.assertTrue(self.run_mesh(mesh,model)[1]['remaining'])

    def test_profile_scope(self):
        kinds=['closed_pocket','right_angle_v_slot','dovetail_slot','inverted_dovetail_slot','tapered_through_bore','tapered_blind_bore']
        self.assertTrue(check.profile_set([dict(kind=k)for k in kinds]))
        self.assertFalse(check.profile_set([dict(kind=k)for k in kinds[:-1]]))
        def feature(k):
            return dict(kind=k,rule='XC-'+k,axis=[0.,0.,1.],native=[dict(stage=dict(
                template='ms_cam_frame',subtype=s,native_sha256=check._SOURCE))
                for s in ('PLANAR_MILL','CONTOUR_PROFILE')])
        a,b=map(feature,kinds[2:4])
        self.assertEqual([True,False],[check.profile(a,t['stage'])for t in a['native']])
        self.assertEqual([True,True],[check.profile(b,t['stage'])for t in b['native']])
        self.assertFalse(check.profile(dict(b,axis=[0.,0.,-1.]),b['native'][0]['stage']))
        b['native'][1]['stage']['template']='other'
        self.assertFalse(check.profile(b,b['native'][0]['stage']))


class NativeScopes(unittest.TestCase):
    def test_shared_mesh_distinct_check_counts(self):
        a=dict(n=7120,counts=[7120,0],same_mesh_count=True,codes=[])
        b=dict(a,counts=[7132,0])
        p=dict(nx_type='PlanarMilling')
        s=dict(nx_type='SurfaceContour')
        ok=check._same_recipe_counts
        self.assertTrue(ok(a,p,b,s))
        self.assertTrue(ok(b,s,a,p))
        self.assertTrue(ok(a,p,a,p))
        for bad in (a,dict(b,n=7132,counts=[7144,0]),dict(b,codes=['DEGENERATE_TRIANGLES']),
                    dict(b,counts=[7132,1]),dict(b,same_mesh_count=False)):
            self.assertFalse(ok(a,p,bad,s))
        self.assertFalse(ok(a,p,b,p))
        self.assertFalse(ok(a,p,b,dict(nx_type='other')))


class DenseRimTests(unittest.TestCase):
    # End of an R6/R12/R16 cylindrical wall from a qualification copy.
    data=[[24495, 39411, 22, 28.875, 150.1428571428571, 14.0, 28.875, 146.30051268266502, 14.0, 28.876779642133364, 146.3010792096333, 14.0], [24515, 39411, 22, 28.763101646027533, 146.2648912315654, 14.0, 28.875, 146.30051268266502, 14.0, 28.875, 150.1428571428571, 14.0], [24962, 39395, 16, 28.876779642133364, 146.3010792096333, 17.6, 28.876779642133364, 146.3010792096333, 14.0, 28.875, 146.30051268266502, 14.0], [24963, 39395, 16, 28.875, 146.30051268266502, 14.0, 28.763101646027533, 146.2648912315654, 17.6, 28.876779642133364, 146.3010792096333, 17.6], [24964, 39395, 16, 28.875, 146.30051268266502, 14.0, 28.763101646027533, 146.2648912315654, 14.0, 28.763101646027533, 146.2648912315654, 17.6]]
    model={39411: [[16.5, 160.5, 14.0], [0.0, 0.0, 1.0], 0.0], 39395: [[27.000000000000004, 151.99999999999997, 23.0], [-0.0, -0.0, -1.0], 6.0]}

    def test_bound_chord_and_area(self):
        xyz,log=fan.optimize(self.data,5.91,rim_data=(self.model,.0009861,.00059166),dense=True)
        self.assertEqual(log['remaining'],[])
        self.assertGreater(log['worst'],.0001001)
        self.assertTrue(log['changes'])
        q,=[c for c in log['changes']if 'shift_mm'in c]
        self.assertLess(q['shift_mm']/q['radius_mm'],.00976)
        self.assertLess(q['max_line_error_mm'],1.e-12)
        self.assertLess(q['rim_deviation_mm'],.00059166)
        self.assertEqual(len(q['double_area']),2)
        for x in q['new']:
            self.assertEqual(check._uf_coordinate(x)*.001*1000,x)

    def test_reject_unqualified_resolution(self):
        for r in [None,(self.model,.00101,.00059),(self.model,.00098,.001)]:
            with self.assertRaises(ValueError):
                fan.optimize(self.data,5.91,rim_data=r,dense=True)

    def test_two_analytic_planes(self):
        a=(355.,158.,32.)
        b=(359.16666666666663,158.,32.)
        p=(359.1208791208795,158.00000000000003,32.)
        c=(355.,158.00000000000003,28.4)
        d=(b[0],158.,28.4)
        f=(360.0107421875,154.912109375,32.)
        xyz={1:[c,a,p],2:[p,d,c],3:[p,b,d],4:[f,p,a],5:[b,p,f]}
        faces={j:(10 if j<4 else 20,22)for j in xyz}
        planes={10:(a,(0.,1.,0.),0.),20:(a,(0.,0.,1.),0.)}
        q,proof=fan.straight_edge(p,list(xyz),xyz,faces,5.91,planes)
        self.assertEqual(proof['axis'],0)
        self.assertEqual(q[1:],p[1:])
        self.assertGreater(proof['after'],.000101)
        for v in [(a,(0.,0.,1.),0.),((0.,158.00001,32.),(0.,1.,0.),0.)]:
            altered=dict(planes)
            altered[10]=v
            self.assertFalse(fan.straight_edge(p,list(xyz),xyz,faces,5.91,altered))
        with self.assertRaises(ValueError):
            fan.straight_edge(p,list(xyz),xyz,faces,5.91)

    def test_notch_contract(self):
        cases=[]
        for kind,seq in check._NOTCH_STAGES.items():
            stages=[dict(template='ms_cam_frame',native_sha256=check._SOURCE,subtype=n) for n in seq]
            row=dict(kind=kind,axis=[0.,0.,1.],rule='XC-corner_through_notch'if kind=='through_notch'else 'XC-'+kind,
                     native=[dict(stage=st)for st in stages])
            cases.append(row)
            for st in stages:
                self.assertEqual(check.notch(row,st),st['subtype']!='CAVITY_ROUGH')
                self.assertFalse(check.notch(dict(row,axis=[0.,1.,0.]),st))
                self.assertFalse(check.notch(dict(row,rule='different'),st))
                self.assertFalse(check.notch(dict(row,native=row['native'][:-1]),st))
                self.assertFalse(check.notch(row,dict(st,native_sha256='other')))
        self.assertTrue(check.notch_set(cases))
        self.assertFalse(check.notch_set(cases[1:]))
        self.assertFalse(check.notch_set(cases+[{'kind':'other'}]))


class EdgeGridTests(unittest.TestCase):
    # Six triangles incident to an internal point on one R14 facet chord.
    data=[[457, 39589, 16, 315.002848937775, 5.203274379244597, 33.00000000000001, 315.002848937775, 5.203274379244597, 35.0, 314.9999999999998, 5.195905113322477, 35.0], [458, 39589, 16, 314.9999999999998, 5.195905113322477, 35.0, 314.88270385000334, 4.892498514387392, 33.00000000000001, 315.002848937775, 5.203274379244597, 33.00000000000001], [459, 39589, 16, 314.9999999999998, 5.195905113322477, 35.0, 314.88270385000334, 4.892498514387392, 35.0, 314.88270385000334, 4.892498514387392, 33.00000000000001], [118346, 39630, 22, 312.8571428571417, 6.375000000000005, 35.0, 314.88270385000334, 4.892498514387392, 35.0, 314.9999999999998, 5.195905113322477, 35.0], [118350, 39630, 22, 314.99999999999886, 6.375000000000005, 35.0, 314.9999999999998, 5.195905113322477, 35.0, 315.002848937775, 5.203274379244597, 35.0], [119976, 39630, 22, 314.9999999999998, 5.195905113322477, 35.0, 314.99999999999886, 6.375000000000005, 35.0, 312.8571428571417, 6.375000000000005, 35.0]]
    model={39589: [[328.0, 0.0, 27.0], [-0.0, -0.0, -1.0], 14.0], 39630: [[180.0, 85.0, 35.0], [0.0, 0.0, 1.0], 0.0]}

    def test_native_coordinate_round_trip(self):
        def solve(edge):
            return fan.optimize(self.data,3.033347,rim_data=(self.model,.0009991,.00059946),
                                dense=True,edge_grid=edge)[1]
        self.assertTrue(solve(False)['remaining'])
        qa=solve(True)
        self.assertFalse(qa['remaining'])
        self.assertGreater(qa['worst'],.0001001)
        ch,=[c for c in qa['changes']if 'chord_sag_mm'in c]
        self.assertEqual(ch['radius_mm'],14.)
        self.assertLess(ch['max_line_error_mm'],1.e-12)
        self.assertLess(ch['chord_sag_mm'],.0009991)
        self.assertLess(ch['rim_deviation_mm'],.00059946)
        self.assertEqual(ch['old'][2],ch['new'][2])
        self.assertEqual(len(ch['double_area']),2)
        for x in ch['new']:
            self.assertEqual(check._uf_coordinate(x)*.001*1000,x)

    def test_edge_grid_requires_tight_bounds(self):
        for dense,r in [(False,(self.model,.0009991,.00059946)),(True,None),
                        (True,(self.model,.0011,.0006)),(True,(self.model,.0009991,.001))]:
            with self.assertRaises(ValueError):
                fan.optimize(self.data,3.033347,rim_data=r,dense=dense,edge_grid=True)

    def test_edge_grid_rejects_unrelated_wall(self):
        model=dict(self.model)
        for k,(p,d,r)in list(model.items()):
            if r:model[k]=(p,d,r+.001)
        qa=fan.optimize(self.data,3.033347,rim_data=(model,.0009991,.00059946),dense=True,edge_grid=True)[1]
        self.assertTrue(qa['remaining'])

    def test_edge_grid_stage_contract(self):
        cases=[]
        for k,seq in check._EDGE_STAGES.items():
            stages=[dict(template='ms_cam_frame',native_sha256=check._SOURCE,subtype=n)for n in seq]
            row=dict(kind=k,axis=[0.,0.,1.],rule='XC-'+k,native=[dict(stage=st)for st in stages])
            cases.append(row)
            for st in stages:
                self.assertEqual(check.edge_match(row,st),st['subtype']!='CAVITY_ROUGH')
                for bad in (dict(row,rule='XC-corner_through_notch'),dict(row,axis=[0.,-1.,0.]),
                            dict(row,native=row['native'][:-1])):
                    self.assertFalse(check.edge_match(bad,st))
                self.assertFalse(check.edge_match(row,dict(st,native_sha256='other')))
        self.assertTrue(check.edge_set(cases))
        self.assertFalse(check.notch_set(cases))
        self.assertFalse(check.edge_set(cases[1:]))
        self.assertFalse(check.edge_set(cases+[{'kind':'other'}]))


class IslandCapTests(unittest.TestCase):
    data=[[56369, 39206, 16, 42.1121756241819, 50.767755475910185, 12.25, 42.1121756241819, 50.767755475910185, 13.999999999999998, 42.0475487800505, 50.69866666666667, 14.0], [56370, 39206, 16, 42.0475487800505, 50.69866666666667, 14.0, 42.04588784269851, 50.69689105491556, 12.25, 42.1121756241819, 50.767755475910185, 12.25], [57951, 39206, 16, 42.0475487800505, 50.69866666666667, 14.0, 42.04588784269851, 50.69689105491556, 13.999999999999998, 42.04588784269851, 50.69689105491556, 12.25], [59568, 39196, 22, 40.50222222222221, 52.49777777777778, 14.0, 40.50222222222221, 50.69866666666667, 14.0, 42.0475487800505, 50.69866666666667, 14.0], [59570, 39196, 22, 42.0475487800505, 50.69866666666667, 14.0, 42.1121756241819, 50.767755475910185, 13.999999999999998, 40.50222222222221, 52.49777777777778, 14.0], [59839, 39196, 22, 42.04588784269851, 50.69689105491556, 13.999999999999998, 42.0475487800505, 50.69866666666667, 14.0, 40.50222222222221, 50.69866666666667, 14.0]]
    model={39206: [[45.0, 48.0, 6.999999999999999], [-0.0, -0.0, -1.0], 4.0], 39196: [[45.0, 48.0, 14.0], [0.0, 0.0, 1.0], 0.0]}

    def solve(self,items,on):
        return fan.optimize(items,2.749605,dense=True,edge_grid=True,aligned_caps=on,
                            rim_data=(self.model,.0009991,.00059946))[1]

    def test_cap_plane_readback(self):
        self.assertTrue(self.solve(self.data,False)['remaining'])
        qa=self.solve(self.data,True)
        self.assertFalse(qa['remaining'])
        ch,=[c for c in qa['changes']if 'chord_sag_mm'in c]
        self.assertNotEqual(ch['old'][2],ch['ends'][0][2])
        self.assertEqual(ch['ends'][1][2],ch['ends'][0][2])
        self.assertEqual(ch['old'][2],ch['new'][2])
        self.assertLess(abs(ch['ends'][0][2]-ch['old'][2]),1.e-12)
        self.assertEqual(len(ch['double_area']),2)

    def test_tilted_rim_rejected(self):
        ch,=[c for c in self.solve(self.data,True)['changes']if 'chord_sag_mm'in c]
        for dz in (1.e-13,1.e-5):
            altered=[list(t) for t in self.data]
            for t in altered:
                for i in (3,6,9):
                    if tuple(t[i:i+3])==ch['ends'][0]:t[i+2]+=dz
            self.assertTrue(self.solve(altered,True)['remaining'])

    def test_alignment_requires_dense_mode(self):
        with self.assertRaises(ValueError):
            fan.optimize(self.data,2.749605,aligned_caps=True)

    def test_island_steps_and_scope(self):
        rows=[{'kind':k}for k in ('boss_or_top_plane','blind_bore','stepped_through_bore')]
        for k,seq in check._ISLAND_STAGES.items():
            stages=[dict(template='ms_cam_frame',native_sha256=check._SOURCE,subtype=n)for n in seq]
            row=dict(kind=k,rule='XC-'+k,axis=[0.,0.,1.],native=[dict(stage=st)for st in stages])
            rows.append(row)
            for st in stages:
                self.assertEqual(check.edge_match(row,st),st['subtype']!='CAVITY_ROUGH')
                self.assertFalse(check.edge_match(dict(row,rule='XC-other'),st))
                self.assertFalse(check.edge_match(dict(row,axis=[1.,0.,0.]),st))
                self.assertFalse(check.edge_match(row,dict(st,template='other')))
        self.assertFalse(check.edge_set(rows))
        self.assertTrue(check.island_set(rows))
        self.assertFalse(check.island_set(rows[1:]))
        self.assertFalse(check.island_set(rows+[dict(kind='other')]))


class MixedFloorTests(unittest.TestCase):
    def hole(self):
        return dict(kind='stepped_blind_bore',rule='XC-stepped_blind_bore',axis=[0.,0.,1.],
             native=[dict(stage=dict(template='ms_cam_hole',native_sha256=check._HOLE_SOURCE,subtype=k))
                     for k in ('DRILLING','COUNTERBORING','PLANAR_FLOOR')])

    def test_only_planar_hole_stage(self):
        row=self.hole()
        self.assertEqual([check.mixed_match(row,r['stage'])for r in row['native']],[False,False,True])
        stage=row['native'][2]['stage']
        self.assertFalse(check.mixed_match(dict(row,axis=[0.,0.,-1.]),stage))
        self.assertFalse(check.mixed_match(dict(row,kind='stepped_through_bore'),stage))
        self.assertFalse(check.mixed_match(row,dict(stage,native_sha256=check._SOURCE)))

    def test_reject_partial_or_reordered_hole_template(self):
        row=self.hole()
        stage=row['native'][2]['stage']
        self.assertFalse(check.bore_floor(dict(row,native=row['native'][1:]),stage))
        self.assertFalse(check.bore_floor(dict(row,native=row['native'][::-1]),stage))
        row['native'][0]['stage']['template']='ms_cam_frame'
        self.assertFalse(check.bore_floor(row,stage))

    def test_mixed_families_do_not_overlap(self):
        group=[dict(kind=k)for k in check._MIXED_KINDS]
        self.assertTrue(check.mixed_set(group))
        self.assertFalse(check.mixed_set(group[1:]))
        self.assertFalse(check.mixed_set(group+[dict(kind='unrelated')]))
        self.assertFalse(any(f(group)for f in [check.notch_set,check.edge_set,check.island_set,check.profile_set]))

    def test_mixed_recipe_requires_own_dense_grid(self):
        for args in [dict(),dict(dense=True),dict(dense=True,edge_grid=True,aligned_caps=True)]:
            with self.assertRaisesRegex(ValueError,'unsupported mixed geometry grid'):
                fan.optimize([[1,1,22,0.,0.,0.,1.,0.,0.,0.,1.,0.]],3.,mixed_pockets=True,**args)


class ExtendedProfileTests(unittest.TestCase):
    def sequence(self,k,steps):
        stages=[dict(template='ms_cam_frame',native_sha256=check._SOURCE,subtype=x)for x in steps]
        row=dict(kind=k,rule='XC-'+k,axis=[0.,0.,1.],native=[dict(stage=st)for st in stages])
        for i,st in enumerate(stages):
            self.assertEqual(check.profile(row,st),i>0)
            self.assertFalse(check.profile(dict(row,axis=[1.,0.,0.]),st))
            self.assertFalse(check.profile(dict(row,rule='XC-invalid'),st))
            self.assertFalse(check.profile(dict(row,native=row['native'][1:]),st))
            self.assertFalse(check.profile(row,dict(st,native_sha256=check._HOLE_SOURCE)))
        self.assertFalse(check.profile_set([row]))

    def test_through_profile(self):
        self.sequence('through_profile',('CAVITY_ROUGH','PLANAR_PROFILE'))

    def test_step_region(self):
        self.sequence('step_region',('FACEMILL_FLOOR','FINISH_WALLS','PLANAR_FLOOR'))

class ChannelEdgeTests(unittest.TestCase):
    star=[([[10114, 39740, 16, 272.60330243470537, 5.416666666666667, 13.594186792585488, 272.19204614619844, 5.416666666666667, 13.41475750813478, 272.2222222222222, 0.0, 13.427923195517058], [10115, 39740, 16, 272.19204614619844, 5.416666666666667, 13.41475750813478, 272.19204614619844, 0.0, 13.41475750813478, 272.2222222222222, 0.0, 13.427923195517058], [10933, 39740, 16, 272.2222222222222, 0.0, 13.427923195517058, 272.60330243470537, 0.0, 13.594186792585488, 272.60330243470537, 5.416666666666667, 13.594186792585488], [18980, 39780, 22, 272.2222222222222, 0.0, 9.999999999999998, 272.2222222222222, 0.0, 13.427923195517058, 272.19204614619844, 0.0, 13.41475750813478], [19418, 39780, 22, 272.60330243470537, 0.0, 13.594186792585488, 272.2222222222222, 0.0, 13.427923195517058, 272.2222222222222, 0.0, 9.999999999999998]], {39740: [[270.0, 65.0, 19.0], [-0.0, -1.0, -0.0], 6.0], 39780: [[175.00000000000003, 0.0, 17.5], [0.0, -1.0, -0.0], 0.0]}), ([[585, 39772, 16, 137.99512661615276, 10.727272727272725, 34.720804026379994, 137.99512661615276, 5.363636363636363, 34.720804026379994, 138.0, 5.416666666666667, 35.0], [586, 39772, 16, 137.99512661615276, 5.363636363636363, 34.720804026379994, 138.0, 5.363636363636363, 35.0, 138.0, 5.416666666666667, 35.0], [614, 39772, 16, 138.0, 5.416666666666667, 35.0, 138.0, 10.727272727272725, 35.0, 137.99512661615276, 10.727272727272725, 34.720804026379994], [1384, 39771, 22, 140.80000000000004, 5.416666666666667, 35.0, 138.0, 5.416666666666667, 35.0, 138.88888888888889, 0.0, 35.0], [1385, 39771, 22, 138.88888888888889, 0.0, 35.0, 138.0, 5.416666666666667, 35.0, 138.0, 5.363636363636363, 35.0], [1388, 39771, 22, 138.0, 10.727272727272725, 35.0, 138.0, 5.416666666666667, 35.0, 140.80000000000004, 5.416666666666667, 35.0]], {39772: [[130.0, 29.5, 35.0], [-0.0, -1.0, -0.0], 8.0], 39771: [[130.0, 65.0, 35.0], [0.0, 0.0, 1.0], 0.0]})]

    def solve(self,k,operation=None):
        mesh,model=self.star[k]
        if operation:
            import copy
            mesh,model=copy.deepcopy((mesh,model))
            operation(mesh,model)
        return fan.optimize(mesh,7.943673,rim_data=(model,.00493669,.00493669*.6),dense=True,edge_grid=True,axial=True)[1]

    def test_rotated_circular_seam(self):
        result=self.solve(0)
        self.assertFalse(result['remaining'])
        c,=result['changes']
        self.assertEqual(c['radial_axis'],1)
        self.assertEqual(c['old'][1],c['new'][1])
        self.assertLessEqual(c['max_line_error_mm'],1.e-12)
        self.assertGreater(c['after'],.0001001)
        self.assertLess(c['rim_deviation_mm'],.00493669*.6)

    def test_generator_on_plane(self):
        result=self.solve(1)
        self.assertFalse(result['remaining'])
        c,=result['changes']
        self.assertEqual((c['axis'],c['generator_axis']),(1,1))
        self.assertEqual(c['old'][::2],c['new'][::2])
        a,b=sorted(pt[1]for pt in c['ends'])
        self.assertTrue(a<c['new'][1]<b)
        self.assertEqual(c['generator_radius_mm'],8.)
        self.assertEqual(len(c['double_area']),2)

    def test_reject_other_generator(self):
        def mutate(mesh,model):
            q=next(row for row in mesh if row[2]==16)
            i=next(i for i in (3,6,9) if q[i]!=138.)
            q[i]+=.000001
        self.assertTrue(self.solve(1,mutate)['remaining'])

    def test_reject_ambiguous_axis_and_radius(self):
        def tilt(mesh,model):
            ft=next(row[1]for row in mesh if row[2]==16)
            model[ft][1][0]=.00001
        def radius(mesh,model):
            ft=next(row[1]for row in mesh if row[2]==16)
            model[ft][2]+=.0001
        for k in range(2):
            self.assertTrue(self.solve(k,tilt)['remaining'])
            self.assertTrue(self.solve(k,radius)['remaining'])

    def test_axial_policy_kept_separate(self):
        mesh,model=self.star[0]
        for params in [dict(axial=False),dict(mixed_pockets=True,axial=True),dict(aligned_caps=True,axial=True)]:
            with self.assertRaises(ValueError):
                fan.optimize(mesh,7.943673,dense=True,edge_grid=True,rim_data=(model,.00493669,.00493669*.6),**params)

class FloorToleranceTests(unittest.TestCase):
    def setUp(self):
        self.nx=Mock()
        self.uf=self.nx.UF.UFSession.GetUFSession.return_value
        self.fac=self.uf.Facet
        self.fac.AskModelsOfSolid.return_value=(1,[901])
        self.uf.Obj.AskTypeAndSubtype.return_value=(139,0)
        self.fac.IsModelUpToDate.return_value=True
        self.fac.AskSolidOfModel.return_value=17
        self.fac.AskNFacetsInModel.return_value=1772
        self.ctx=dict(fan_prior_models=[],body=S(Tag=17),part=Mock(),setup=Mock())
        self.builder=self.ctx['setup'].CreatePreprocessGeometryBuilder.return_value
        self.settings=S(SpecifyMaxFacetSize=False,SpecifySurfaceTolerance=True,
          SpecifyCurveTolerance=True,CurveDistTolerance=.006,SilhChordTolerance=.005,
          SilhViewDirection=[0.,0.,1.],SpecifyViewDirection=True,
          SurfaceAngularTolerance=.4,CurveAngularTolerance=.4,CurveMaxLength=1000000.,SurfaceDistTolerance=.01)
        self.fac.AskModelParameters.return_value=self.settings
        self.builder.Commit.side_effect=self.refine

    def refine(self):
        self.settings.SurfaceDistTolerance=.005
        self.settings.CurveDistTolerance=.003
        self.settings.SilhChordTolerance=.0025

    def call(self):
        from unittest.mock import patch
        with patch.object(check,'fingerprint',side_effect=['coarse','fine']):
            return check.floor_mesh(self.ctx,self.nx,.005)

    def test_native_floor(self):
        record=self.call()
        self.assertEqual((record['input_mesh'],record['floor_mesh']),('coarse','fine'))
        self.assertEqual(self.builder.TriangleTolerance,.005)
        self.builder.Commit.assert_called_once()
        self.builder.Destroy.assert_called_once()
        self.assertIsNone(self.call())
        self.builder.Create.assert_called_once()

    def test_no_coarsening(self):
        self.settings.SurfaceDistTolerance=.001
        self.assertIsNone(self.call())
        self.builder.Create.assert_not_called()

    def test_foreign_geometry(self):
        self.ctx['fan_prior_models']=[901]
        with self.assertRaises(ValueError):self.call()
        self.ctx['fan_prior_models']=[]
        self.fac.AskSolidOfModel.return_value=22
        with self.assertRaises(ValueError):self.call()
        self.builder.Create.assert_not_called()

    def test_finer_curve_cannot_be_coarsened(self):
        self.settings.CurveDistTolerance=.0003
        with self.assertRaises(ValueError):self.call()
        self.builder.Create.assert_not_called()

    def test_wrong_native_result(self):
        self.builder.Commit.side_effect=None
        with self.assertRaises(ValueError):self.call()
        self.builder.Destroy.assert_called_once()

    def test_builder_failure(self):
        self.builder.Commit.side_effect=RuntimeError()
        with self.assertRaises(RuntimeError):self.call()
        self.builder.Destroy.assert_called_once()

    def lease(self):
        from unittest.mock import patch
        self.ctx['axial_set']=True
        self.ctx['part'].Tag=101
        self.nx.Session.GetSession.return_value.Parts.Work=self.ctx['part']
        self.call()
        self.op=dict(name='F',floor_preprocess={},retained=True,planar_trial=True,stage=dict(subtype='PLANAR_FLOOR'))
        self.record=dict(rows=[dict(axis=[0.,0.,1.],native=[dict(attempts=[self.op])])])
        with patch.object(check,'owned_mesh',return_value=dict(mapped_sha256='a',faces=63)):
            check.capture_floor(self.ctx,self.nx,self.record,{})
        self.ctx['fan_prior_models']=[999]

    def verify(self,digest='a'):
        from unittest.mock import patch
        with patch.object(check,'owned_mesh',return_value=dict(mapped_sha256=digest,faces=63)),patch.object(check,'axial_match',return_value=True):
            check.verify_owner(self.ctx,self.nx,self.record,{})

    def test_cache_requires_exact_mapping(self):
        self.lease()
        with self.assertRaises(ValueError):self.verify('b')
        self.assertNotIn('reopened_floor',self.ctx)
        self.verify()
        self.assertEqual(self.record['floor_cache']['on_reopen'],self.record['floor_cache']['before_save'])
        with self.assertRaises(ValueError):self.verify()

    def test_unowned_cache_excluded(self):
        self.lease()
        self.record.pop('floor_cache')
        with self.assertRaises(ValueError):self.verify()
        self.assertNotIn('reopened_floor',self.ctx)

    def test_no_replay_on_multiple_caches(self):
        self.lease()
        self.ctx['fan_prior_models']=[901,902]
        with self.assertRaises(ValueError):self.verify()

    def test_no_replay_on_mismatched_step(self):
        self.lease()
        self.op['stage']['subtype']='PLANAR_MILL'
        with self.assertRaises(ValueError):self.verify()

    def test_wrong_owner_blocks_capture(self):
        self.lease()
        self.ctx['fan_prior_models']=[]
        self.ctx['body']=S(Tag=17)
        with self.assertRaises(ValueError):check.capture_floor(self.ctx,self.nx,{},{})

    def test_unexpected_faces(self):
        self.fac.AskModelParameters.return_value=self.settings
        self.fac.AskModelParameters.side_effect=None
        self.ctx['body'].GetFaces=lambda:[]
        with self.assertRaises(ValueError):check.owned_mesh(self.ctx['body'],901,{'analysis':{'faces':[]}},self.nx)

class SplitChordTests(unittest.TestCase):
    # Local incident triangles for both grid cuts from the same R9 chord.
    sample=[[98.51717527086265, 103.00000000000003, 34.99999999999999], [6549, 7433, 47014, 47016], [[6532, 39310, 22, 95.55555555555547, 100.00000000000001, 34.99999999999999, 98.57142857142848, 100.00000000000001, 34.99999999999999, 98.57142857142851, 102.92012685741085, 34.99999999999999], [6533, 39310, 22, 98.57142857142851, 102.92012685741085, 34.99999999999999, 95.55555555555547, 103.00000000000003, 34.99999999999999, 95.55555555555547, 100.00000000000001, 34.99999999999999], [6549, 39310, 22, 95.55555555555547, 103.00000000000003, 34.99999999999999, 98.51717527086265, 103.00000000000003, 34.99999999999999, 98.4940196389911, 103.03409033306599, 34.99999999999999], [7433, 39310, 22, 98.57142857142851, 102.92012685741085, 34.99999999999999, 98.51717527086265, 103.00000000000003, 34.99999999999999, 95.55555555555547, 103.00000000000003, 34.99999999999999], [7434, 39310, 22, 98.6171703749844, 102.85278456561298, 34.99999999999999, 98.57142857142851, 102.92012685741085, 34.99999999999999, 98.57142857142848, 100.00000000000001, 34.99999999999999], [47014, 39302, 16, 98.4940196389911, 103.03409033306599, 32.666666666666664, 98.51717527086265, 103.00000000000003, 34.99999999999999, 98.57142857142851, 102.92012685741085, 34.99999999999999], [47015, 39302, 16, 98.57142857142851, 102.92012685741085, 34.99999999999999, 98.6171703749844, 102.85278456561298, 32.666666666666664, 98.4940196389911, 103.03409033306599, 32.666666666666664], [47016, 39302, 16, 98.4940196389911, 103.03409033306599, 32.666666666666664, 98.4940196389911, 103.03409033306599, 34.99999999999999, 98.51717527086265, 103.00000000000003, 34.99999999999999], [47962, 39302, 16, 98.57142857142851, 102.92012685741085, 34.99999999999999, 98.6171703749844, 102.85278456561298, 34.99999999999999, 98.6171703749844, 102.85278456561298, 32.666666666666664]], {'39310': [[85.0, 84.99999999999999, 34.99999999999999], [0.0, 0.0, 1.0], 0.0], '39302': [[106.0, 108.0, 31.499999999999996], [-0.0, -0.0, -1.0], 9.000000000000002]}, [4.277056000000002, 0.0009963, 0.00059778], [[98.52259389613327, 102.99202255670417, 34.99999999999999], {'old': [98.51717527086265, 103.00000000000003, 34.99999999999999], 'new': [98.52259389613327, 102.99202255670417, 34.99999999999999], 'owners': [39302, 39310], 'ends': [[98.57142857142851, 102.92012685741085, 34.99999999999999], [98.4940196389911, 103.03409033306599, 34.99999999999999]], 'parent_chord': [[98.4940196389911, 103.03409033306599, 34.99999999999999], [98.6171703749844, 102.85278456561298, 34.99999999999999]], 'fixed_split': [98.57142857142851, 102.92012685741085, 34.99999999999999], 'triangles': 4, 'double_area': ['164193736414549/70368744177664', '417825159961471774790092841/1237940039285380274899124224'], 'before': 6.728959007118451e-05, 'after': 0.0001020942289603477, 'chord_sag_mm': 0.0006672175806183844, 'radius_mm': 9.000000000000002, 'max_line_error_mm': 8.544519119567584e-15, 'rim_deviation_mm': 0.00047556174754426195, 'center': [106.0, 108.0, 31.499999999999996], 'shift_mm': 0.009643707863785453, 'fid': 6549, 'local': 1}]]

    def solve(self,*,split=True,mutate=None):
        import copy
        p,ids,local,md,limits,result=copy.deepcopy(self.sample)
        if mutate:mutate(local,md,result[1])
        geom={k:[tuple(a[x:x+3])for x in (0,3,6)]for k,ft,typ,*a in local}
        faces={k:(ft,typ)for k,ft,typ,*a in local}
        index={}
        for k,tri in geom.items():
            for q in tri:index.setdefault(q,[]).append(k)
        out=fan._chord_star(tuple(p),ids,geom,faces,{int(k):v for k,v in md.items()},*limits,
            dense=True,edge_grid=True,axial=True,aligned_caps=True,seam_index=index if split else None)
        if out:
            fresh,proof=out
            self.assertEqual(tuple(result[0]),fresh)
            self.assertEqual(proof['fixed_split'],tuple(result[1]['fixed_split']))
            self.assertEqual(proof['double_area'],result[1]['double_area'])
            self.assertLess(proof['chord_sag_mm'],limits[1])
            self.assertLess(proof['rim_deviation_mm'],limits[2])
            self.assertLess(proof['max_line_error_mm'],1e-12)
            for k in ids:self.assertGreater(fan.good([fresh if x==tuple(p)else x for x in geom[k]]),.0001001)
        return out

    def test_solve_requires_second_fan(self):
        self.assertIsNone(self.solve(split=False))
        self.assertIsNotNone(self.solve())

    def test_moved_remote_sample(self):
        def change(t,md,proof):
            for v in t:
                for i in (3,6,9):
                    if v[i:i+3]==proof['parent_chord'][1]:v[i+1]+=.0002
        self.assertIsNone(self.solve(mutate=change))

    def test_displaced_split(self):
        def change(t,md,proof):
            for v in t:
                for i in (3,6,9):
                    if v[i:i+3]==proof['fixed_split']:v[i]+=.0000001
        self.assertIsNone(self.solve(mutate=change))

    def test_unrelated_incident_owner(self):
        def change(t,md,proof):
            v=next(v for v in t if any(v[i:i+3]==proof['parent_chord'][1]for i in (3,6,9)))
            v[1]+=100000
        self.assertIsNone(self.solve(mutate=change))

    def test_unsafe_recipe_rejected(self):
        for cfg in (dict(),dict(axial=True),dict(axial=True,aligned_caps=True)):
            with self.assertRaises(ValueError):
                fan.optimize(mesh([TOP,SIDE]),4.,dense=True,edge_grid=True,split_seams=True,rim_data=({},.002,.001),**cfg)

class ObliqueSeamTests(unittest.TestCase):
    # Two local vertex fans from the 16-face inclined part. NX IDs are fixture-local.
    samples=[((98.75000000000006, 49.8481755150812, 44.00000000000001), [[851, 38800, 16, 99.78539596624542, 50.63657263115062, 42.25977859709836, 98.93963748899179, 49.73319142161893, 44.00000000000001, 98.75000000000006, 49.8481755150812, 44.00000000000001], [1083, 38800, 16, 98.75000000000006, 49.8481755150812, 44.00000000000001, 98.74126312450443, 49.85347299984489, 44.00000000000001, 99.78539596624542, 50.63657263115062, 42.25977859709836], [4901, 38809, 22, 101.37500000000007, 51.15384615384614, 44.00000000000001, 98.75000000000007, 51.15384615384614, 44.00000000000001, 98.75000000000006, 49.8481755150812, 44.00000000000001], [4903, 38809, 22, 98.75000000000006, 49.8481755150812, 44.00000000000001, 98.93963748899179, 49.73319142161893, 44.00000000000001, 101.37500000000007, 51.15384615384614, 44.00000000000001], [5279, 38809, 22, 98.74126312450443, 49.85347299984489, 44.00000000000001, 98.75000000000006, 49.8481755150812, 44.00000000000001, 98.75000000000007, 51.15384615384614, 44.00000000000001]], {38800: [[101.33889140225276, 49.75416855168957, 33.43518099624541], [-0.48000000000000004, -0.36, 0.8], 5.0], 38809: [[124.99999999999999, 55.00000000000001, 44.00000000000001], [0.0, 0.0, 1.0], 0.0]}, 3.7183529, 0.0049963, 0.0029977800000000002, {'old': (98.75000000000006, 49.8481755150812, 44.00000000000001), 'new': (98.76859759667074, 49.83689911712253, 44.000000000000014), 'ends': [(98.74126312450443, 49.85347299984489, 44.00000000000001), (98.93963748899179, 49.73319142161893, 44.00000000000001)], 'owners': [38800, 38809], 'oblique': True, 'triangles': 5, 'before': 1.0500698945370424e-05, 'after': 0.00010323207199924855, 'center': [101.33889140225276, 49.75416855168957, 33.43518099624541], 'inclined_axis': [-0.48000000000000004, -0.36, 0.8], 'radius_mm': 5.0, 'chord_sag_mm': 0.0012782767463734857, 'rim_deviation_mm': 0.0006074251253354035, 'double_area': ['21937067459049139581332155147324857301816327/44601490397061246283071436545296723011960832', '4937189918914357686664799255/1237940039285380274899124224'], 'shift_mm': 0.021749201200227424, 'max_line_error_mm': 9.167689196324558e-15, 'fid': 1083, 'local': 0}), ((185.37500000000006, 58.83333333333323, 44.00000000000001), [[5165, 38809, 22, 187.99999999999983, 58.84615384615383, 44.00000000000001, 185.37499999999986, 58.84615384615383, 44.00000000000001, 185.37500000000006, 58.83333333333323, 44.00000000000001], [5166, 38809, 22, 185.37500000000006, 58.83333333333323, 44.00000000000001, 186.8571428571429, 56.85714285714281, 44.00000000000001, 187.99999999999983, 58.84615384615383, 44.00000000000001], [5201, 38809, 22, 185.37500000000006, 58.83333333333323, 44.00000000000001, 185.37499999999986, 58.84615384615383, 44.00000000000001, 185.3653846153846, 58.84615384615383, 44.00000000000001], [24981, 38805, 22, 185.31428571428583, 58.91428571428574, 41.800000000000004, 185.37500000000006, 58.83333333333323, 44.00000000000001, 185.3653846153846, 58.84615384615383, 44.00000000000001], [24982, 38805, 22, 186.85714285714297, 56.85714285714288, 41.800000000000004, 186.8571428571429, 56.85714285714281, 44.00000000000001, 185.37500000000006, 58.83333333333323, 44.00000000000001], [24983, 38805, 22, 185.37500000000006, 58.83333333333323, 44.00000000000001, 185.31428571428583, 58.91428571428574, 41.800000000000004, 186.85714285714297, 56.85714285714288, 41.800000000000004]], {38805: [[183.0, 62.0, 38.5], [-0.8, -0.5999999999999999, 0.0], 0.0], 38809: [[124.99999999999999, 55.00000000000001, 44.00000000000001], [0.0, 0.0, 1.0], 0.0]}, 3.7183529, 0.0049963, 0.0029977800000000002, {'old': (185.37500000000006, 58.83333333333323, 44.00000000000001), 'new': (185.39830872252753, 58.80225503662994, 44.000000000000014), 'ends': [(185.3653846153846, 58.84615384615383, 44.00000000000001), (186.8571428571429, 56.85714285714281, 44.00000000000001)], 'owners': [38805, 38809], 'oblique': True, 'triangles': 6, 'before': 1.1926538486806137e-05, 'after': 0.00014232174052586366, 'double_area': ['15190723161696778547144139505370355084574714886537479179187054886579122029/1365222268247881305849999015550051985664449342715371312973323296059686912', '12974302262957779921742786377/2475880078570760549798248448'], 'shift_mm': 0.03884787087911832, 'max_line_error_mm': 7.724646292613836e-15, 'fid': 5165, 'local': 2})]

    def solve(self,index,alter=None):
        import copy
        p,entries,model,width,tol,curve,want=copy.deepcopy(self.samples[index])
        xyz={k:[tuple(a[i:i+3])for i in (0,3,6)]for k,ft,kind,*a in entries}
        faces={k:(ft,kind)for k,ft,kind,*a in entries}
        if alter:alter(xyz,model,want)
        got=fan._oblique_seam(tuple(p),list(xyz),xyz,faces,model,width,tol,curve)
        if got:
            pt,proof=got
            self.assertEqual(proof['new'],tuple(want['new']))
            self.assertEqual(proof['double_area'],want['double_area'])
            self.assertLessEqual(proof['max_line_error_mm'],1e-12)
            for tri in xyz.values():
                self.assertGreater(fan.good([pt if x==tuple(p) else x for x in tri]),.0001001)
        return got

    def test_oblique_cylinder(self):
        _,proof=self.solve(0)
        self.assertAlmostEqual(proof['inclined_axis'][2],.8)
        self.assertLess(proof['chord_sag_mm'],.0049963)

    def test_oblique_plane(self):
        _,proof=self.solve(1)
        self.assertTrue(proof['oblique'])
        self.assertNotIn('center',proof)

    def test_wrong_plane_offset(self):
        def move(xyz,model,want):
            key=want['owners'][1]
            for i,num in enumerate(model[key][1]):
                model[key][0][i]+=.0002*num
        self.assertIsNone(self.solve(1,move))

    def test_oblique_irregular_radius(self):
        def change(xyz,model,want):
            model[want['owners'][0]][2]+=.0001
        self.assertIsNone(self.solve(0,change))

    def test_oblique_moved_generator(self):
        def move(xyz,model,want):
            v=next(t for t in next(iter(xyz.values())) if t!=tuple(want['old'])and t not in want['ends'])
            for tri in xyz.values():
                if v in tri:tri[tri.index(v)]=(v[0]+.00002,v[1],v[2])
        self.assertIsNone(self.solve(0,move))

    def test_requires_both_surfaces(self):
        with self.assertRaises(ValueError):
            fan.optimize(mesh([TOP,SIDE]),4.,dense=True,edge_grid=True,oblique=True,
                         axial=True,rim_data=({},.004,.0024))

class BoreStripTests(unittest.TestCase):
    def rows(self,thread=False):
        def request(kind):
            types=['DRILLING','COUNTERBORING','PLANAR_FLOOR']
            if thread:types.append('THREAD_MILLING')
            return dict(kind=kind,rule='XC-'+kind,axis=[0.,0.,1.],native=[
                dict(stage=dict(template='ms_cam_hole',subtype=t,native_sha256=check._HOLE_SOURCE),
                     attempts=[])for t in types])
        return [request('stepped_blind_bore')for i in range(5)]+[dict(kind=k)for k in
            ('reverse_stepped_bore','stepped_through_bore','blind_bore')]

    def eligible(self,rows,tol=.005,ordinal=2,prior=None):
        target=rows[0]
        nx=S(Session=S(GetSession=lambda:S(IsBatch=True)),BasePart=S(Units=S(Millimeters='mm')))
        builder=S(CutParameters=S(Tolerances=S(Value0=.005,Value1=tol)),Destroy=lambda:None)
        ctx=dict(bore_group=check.bore_group(rows),fan_prior_models=[] if prior is None else prior,
                 part=S(PartUnits='mm'),fan_eligible=rows[:5],cfg={'tolerance':.01},
                 setup=S(CAMOperationCollection=S(CreateBuilder=lambda op:builder)))
        return check.eligibility(ctx,nx,target,target['native'][ordinal],type('PlanarMilling',(),{})())

    def test_accept_original_floor_tolerance(self):
        self.assertEqual(self.eligible(self.rows()),.005)

    def test_thread_remains_separate(self):
        rows=self.rows(True)
        self.assertEqual(self.eligible(rows),.005)
        self.assertIsNone(self.eligible(rows,ordinal=3))
        rows[0]['native'][3]['stage']['native_sha256']='0'*64
        self.assertFalse(check.bore_group(rows))

    def test_only_complete_stepped_groups(self):
        rows=self.rows()
        self.assertFalse(check.bore_group(rows[1:]))
        rows[2]['native'].reverse()
        self.assertFalse(check.bore_group(rows))

    def test_tighter_incoming_and_foreign_cache(self):
        self.assertIsNone(self.eligible(self.rows(),tol=.00499))
        self.assertIsNone(self.eligible(self.rows(),prior=[123]))

    def test_following_bore_reuses_grid_only_for_same_sequence(self):
        rows=self.rows()
        rows[1]['native'][2]['attempts'].append(dict(retained=True,planar_trial={'readback':True}))
        self.assertEqual(self.eligible(rows),.005)
        rows[2]['native'][1]['attempts'].append(dict(retained=True,planar_trial={'readback':True}))
        self.assertIsNone(self.eligible(rows))

    def test_bore_recipe_rejects_another_grid(self):
        with self.assertRaisesRegex(ValueError,'stepped-bore'):
            fan.optimize(mesh([TOP,SIDE]),4.436516000000001,dense=True,axial=True,edge_grid=True,
                         aligned_caps=True,split_seams=True,bore_strips=True,
                         rim_data=({},.0049912,.002994720000000001))

class CountersinkGridTests(unittest.TestCase):
    # Local seam from the countersunk bore with two subdivisions on one arc chord.
    sample=((190.5555555555555, 95.92887368349153, 40.0), [4257, 5738, 5739, 31609, 32144], [[4257, 39401, 22, 186.66666666666654, 96.15384615384616, 40.0, 190.55301001084638, 95.92272819493118, 40.00000000000001, 190.5555555555555, 95.92887368349153, 40.0], [4272, 39401, 22, 190.55555555555543, 96.15384615384616, 40.0, 190.64874220393693, 96.15384615384616, 40.0, 190.6675019530402, 96.19913619455794, 40.00000000000001], [5738, 39401, 22, 190.64874220393693, 96.15384615384616, 40.0, 190.55555555555543, 96.15384615384616, 40.0, 190.5555555555555, 95.92887368349153, 40.0], [5739, 39401, 22, 190.5555555555555, 95.92887368349153, 40.0, 190.55555555555543, 96.15384615384616, 40.0, 186.66666666666654, 96.15384615384616, 40.0], [31609, 39384, 17, 190.64874220393693, 96.15384615384616, 40.0, 190.5555555555555, 95.92887368349153, 40.0, 192.4147575081348, 95.19204614619849, 38.00000000000001], [31610, 39384, 17, 192.50062646478017, 95.39935214591856, 38.00000000000001, 190.6675019530402, 96.19913619455794, 40.00000000000001, 190.64874220393693, 96.15384615384616, 40.0], [31611, 39384, 17, 192.4147575081348, 95.19204614619849, 38.00000000000001, 192.50062646478017, 95.39935214591856, 38.00000000000001, 190.64874220393693, 96.15384615384616, 40.0], [32144, 39384, 17, 190.5555555555555, 95.92887368349153, 40.0, 190.55301001084638, 95.92272819493118, 40.00000000000001, 192.4147575081348, 95.19204614619849, 38.00000000000001]], {39384: [[198.0, 93.0, 38.00000000000001], [0.0, 0.0, -1.0], 6.0, 0.7853981633974484], 39401: [[140.0, 75.0, 40.0], [0.0, 0.0, 1.0], 0.0]}, {'old': (190.5555555555555, 95.92887368349153, 40.0), 'new': (190.5756593161045, 95.97740845486368, 40.0), 'owners': [39384, 39401], 'ends': [(190.55301001084638, 95.92272819493118, 40.00000000000001), (190.64874220393693, 96.15384615384616, 40.0)], 'cone_half_angle_rad': 0.7853981633974484, 'slope': 1.0000000000000002, 'generator_height_mm': -1.999999999999993, 'other_chord_sag_mm': 0.0010490345235127938, 'parent_chord': [(190.55301001084638, 95.92272819493118, 40.00000000000001), (190.6675019530402, 96.19913619455794, 40.00000000000001)], 'fixed_split': (190.64874220393693, 96.15384615384616, 40.0), 'triangles': 5, 'double_area': ['5451501116238708917194116504545336879783/2725750558119355906279294186315023646720', '284828082346056474983008883/309485009821345068724781056'], 'before': 1.3019205810094192e-06, 'after': 0.00010215113070677351, 'chord_sag_mm': 0.0013987126980170572, 'radius_mm': 7.999999999999993, 'max_line_error_mm': 8.042683846752292e-15, 'rim_deviation_mm': 0.0008878181613276581, 'center': [198.0, 93.0, 38.00000000000001], 'shift_mm': 0.05253365797618046, 'fid': 4257, 'local': 2})

    def solve(self,*,allow=True,shift=False,tilt=False,wrong=False):
        import copy
        p,ids,rows,models,want=copy.deepcopy(self.sample)
        if wrong:models[want['owners'][0]][3]+=.002
        tab={k:[tuple(a[i:i+3])for i in (0,3,6)]for k,ft,typ,*a in rows}
        faces={k:(ft,kind)for k,ft,kind,*a in rows}
        index={}
        for k,tri in tab.items():
            for i,q in enumerate(tri):
                if shift and q==want['fixed_split']:q=tri[i]=(q[0]+.00001,q[1],q[2])
                if tilt and q==want['parent_chord'][1]:q=tri[i]=(q[0],q[1],q[2]-.001)
                index.setdefault(q,[]).append(k)
        return fan._chord_star(p,ids,tab,faces,models,5.505854,.0048694,.00292164,
            dense=True,edge_grid=True,aligned_caps=True,axial=True,seam_index=index,chamfer=allow)

    def test_two_crossings_on_frustum(self):
        pt,proof=self.solve()
        expected=self.sample[-1]
        self.assertEqual(expected['new'],pt)
        self.assertEqual(expected['double_area'],proof['double_area'])
        self.assertLess(proof['max_line_error_mm'],1e-12)
        self.assertLess(proof['other_chord_sag_mm'],.0048694)
        self.assertLess(proof['rim_deviation_mm'],.00292164)
        self.assertGreater(proof['after'],.000102)

    def test_default_rejects_double_split_cone(self):
        self.assertIsNone(self.solve(allow=False))

    def test_missing_chord_support(self):
        self.assertIsNone(self.solve(tilt=True))

    def test_bad_cone_angle(self):
        self.assertIsNone(self.solve(wrong=True))

    def test_second_cut_stays_fixed(self):
        self.assertIsNone(self.solve(shift=True))

    def test_annular_stage_order(self):
        stages=('PLANAR_MILL','PLANAR_PROFILE','PLANAR_FLOOR')
        a=[dict(stage=dict(template='ms_cam_frame',native_sha256=check._SOURCE,subtype=k))for k in stages]
        row=dict(rule='XC-annular_groove',axis=[0.,0.,1.],kind='annular_groove',native=a)
        self.assertTrue(all(check.annular_match(row,q['stage'])for q in a))
        a.reverse()
        self.assertFalse(check.annular_match(row,a[0]['stage']))

class TransitionScopeTests(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        for name,ops in [
            ('stepped_through_bore',()),('blind_bore',()),
            ('right_angle_v_slot',('PLANAR_PROFILE','CONTOUR_PROFILE')),
            ('filleted_slot',('CAVITY_ROUGH','PLANAR_FLOOR','FIXED_CONTOUR')),
            ('through_open_slot',('CAVITY_ROUGH','FINISH_WALLS'))]:
            group=[dict(stage=dict(template='ms_cam_frame',subtype=k,native_sha256=check._SOURCE))for k in ops]
            self.rows.append(dict(kind=name,rule='XC-'+name,axis=[0.,0.,1.],native=group))

    def hits(self,row):
        return [v['stage']['subtype']for v in row['native']if check.transition_match(row,v['stage'])]

    def test_exact_family(self):
        self.assertTrue(check.transition_set(self.rows))
        self.assertEqual([self.hits(row)for row in self.rows],[[],[],['PLANAR_PROFILE','CONTOUR_PROFILE'],['PLANAR_FLOOR'],['FINISH_WALLS']])

    def test_foreign_template(self):
        self.rows[3]['native'][0]['stage']['template']='ms_cam_hole'
        self.assertFalse(self.hits(self.rows[3]))

    def test_wrong_hash_in_neighbour_stage(self):
        self.rows[2]['native'][1]['stage']['native_sha256']='0'*64
        self.assertFalse(self.hits(self.rows[2]))

    def test_duplicate_or_missing_feature(self):
        self.assertFalse(check.transition_set(self.rows+[self.rows[1]]))
        self.assertFalse(check.transition_set(self.rows[1:]))

    def test_changed_order(self):
        self.rows[4]['native'].reverse()
        self.assertFalse(self.hits(self.rows[4]))

    def test_wrong_rule_and_axis(self):
        self.rows[3]['axis']=[0.,0.,-1.]
        self.rows[4]['rule']='XC-filleted_slot'
        self.assertFalse(self.hits(self.rows[3]))
        self.assertFalse(self.hits(self.rows[4]))

    def test_different_surface_scope(self):
        a=dict(n=62036,counts=[62036,0],same_mesh_count=True,codes=[])
        b=dict(a,counts=[62048,0])
        self.assertTrue(check._same_recipe_counts(a,dict(nx_type='PlanarMilling'),b,dict(nx_type='SurfaceContour')))
        self.assertFalse(check._same_recipe_counts(a,dict(nx_type='PlanarMilling'),a,dict(nx_type='SurfaceContour')))

    def test_reject_stale_diagnostic(self):
        a=dict(n=62036,counts=[62036,0],same_mesh_count=True,codes=[])
        b=dict(a,codes=['DEGENERATE_TRIANGLES'])
        self.assertFalse(check._same_recipe_counts(a,dict(nx_type='PlanarMilling'),b,dict(nx_type='PlanarMilling')))

class InclinedEndTests(unittest.TestCase):
    sample=((162.50402150782398, 106.24993071295704, 4.999999999999987), [72037, 72039, 82931, 82935, 83270], [[72037, 39063, 22, 162.49999999999991, 105.00000000000009, 5.0, 162.49999999999994, 106.25644042258384, 4.999999999999987, 162.50402150782398, 106.24993071295704, 4.999999999999987], [72039, 39063, 22, 162.50402150782398, 106.24993071295704, 4.999999999999987, 162.53537070925216, 106.19918502072932, 4.999999999999986, 162.49999999999991, 105.00000000000009, 5.0], [82931, 39050, 16, 161.71872032719241, 106.14882270813081, 6.131934982236307, 162.53537070925216, 106.19918502072932, 4.999999999999986, 162.50402150782398, 106.24993071295704, 4.999999999999987], [82935, 39050, 16, 161.67794743864928, 106.24990795817239, 6.10135531582893, 162.50402150782398, 106.24993071295704, 4.999999999999987, 162.49999999999994, 106.25644042258384, 4.999999999999987], [83270, 39050, 16, 162.50402150782398, 106.24993071295704, 4.999999999999987, 161.67794743864928, 106.24990795817239, 6.10135531582893, 161.71872032719241, 106.14882270813081, 6.131934982236307]], {39050: [[155.0, 108.0, 20.999999999999993], [-0.6, -0.0, 0.8000000000000002], 4.0], 39063: [[150.0, 60.0, 5.0], [-0.0, -0.0, -1.0], 0.0]}, {'old': (162.50402150782398, 106.24993071295704, 4.999999999999987), 'new': (162.51756185745958, 106.2280126294346, 4.999999999999987), 'ends': [(162.49999999999994, 106.25644042258384, 4.999999999999987), (162.53537070925216, 106.19918502072932, 4.999999999999986)], 'owners': [39050, 39063], 'oblique': True, 'triangles': 5, 'before': 5.175741641938458e-06, 'after': 0.00010224418639670496, 'center': [155.0, 108.0, 20.999999999999993], 'inclined_axis': [-0.6, -0.0, 0.8000000000000002], 'radius_mm': 4.0, 'chord_sag_mm': 0.0001274669299893283, 'rim_deviation_mm': 0.00012746071427338634, 'before_bounds': (0.00042661376331665224, 0.02830271311993183), 'after_bounds': (0.0004005129331199342, 0.028302636518825152), 'double_area': ['-1007547156144919747289659624610098937829456059350968936448803761162699561/4097292325758625726654413971120648934351308102048390818443565824212992000', '55015527107931661718582081/1237940039285380274899124224'], 'shift_mm': 0.02576321900599615, 'max_line_error_mm': 5.724294291277786e-15, 'fid': 72037, 'local': 2})

    def solve(self,mutate=None):
        import copy
        p,ids,raw,model,expected=copy.deepcopy(self.sample)
        tab={k:[tuple(pts[i:i+3])for i in (0,3,6)]for k,_,_,*pts in raw}
        faces={k:(ft,typ)for k,ft,typ,*pts in raw}
        if mutate:mutate(p,ids,tab,faces,model,expected)
        return fan._inclined_rim(p,ids,tab,faces,model,3.548157,.0008587,.00051522)

    def test_rim_bounds(self):
        q,x=self.solve()
        self.assertEqual(q,self.sample[-1]['new'])
        self.assertEqual(x['before_bounds'],self.sample[-1]['before_bounds'])
        self.assertLessEqual(x['after_bounds'][0],x['before_bounds'][0])
        self.assertLessEqual(x['after_bounds'][1],x['before_bounds'][1])
        self.assertGreater(x['after'],.000102)
        self.assertLess(x['max_line_error_mm'],1.e-12)

    def test_plane_tilt(self):
        def change(p,ids,tab,faces,model,e):
            model[e['owners'][1]][1]=[0.,1.,0.]
        self.assertIsNone(self.solve(change))

    def test_different_radius(self):
        def change(p,ids,tab,faces,model,e):
            model[e['owners'][0]][2]+=.0002
        self.assertIsNone(self.solve(change))

    def test_changed_axis(self):
        def change(p,ids,tab,faces,model,e):
            model[e['owners'][0]][1]=[0.,0.,1.]
        self.assertIsNone(self.solve(change))

    def test_cylinder_strip_damaged(self):
        def change(p,ids,tab,faces,model,e):
            for j in ids:
                if faces[j][1]==16:
                    for i,q in enumerate(tab[j]):
                        if q!=p and q not in e['ends']:
                            tab[j][i]=(q[0],q[1]+.001,q[2])
        self.assertIsNone(self.solve(change))

    def test_invalid_ownership(self):
        def change(p,ids,tab,faces,model,e):
            faces[ids[0]]=(999999,22)
        self.assertIsNone(self.solve(change))

    def test_incompatible_mesh(self):
        with self.assertRaises(ValueError):
            fan.optimize(self.sample[2],3.548157,oblique=True,tilted_caps=True,axial=True,dense=True,edge_grid=True,
                         rim_data=(self.sample[3],.0008587,.00051522),plane_data={1:((0.,0.,0.),(0.,0.,1.))})

    def test_incomplete_group(self):
        self.assertFalse(check.tilt_set([]))
        self.assertFalse(check.tilt_match(dict(kind='single_island_floor',rule='XC-single_island_floor',axis=[0.,0.,1.]),
            dict(template='ms_cam_frame',subtype='PLANAR_FLOOR',native_sha256=check._SOURCE)))

class CrossingTests(unittest.TestCase):
    def proof(self,theta=.025,height=.1,change=.001):
        from unittest.mock import patch
        import math
        p=(3.,0.,0.)
        q=(3.*math.cos(change),3.*math.sin(change),height)
        a=(3.,0.,.5)
        b=(3.*math.cos(theta),3.*math.sin(theta),0.)
        xyz={1:[p,a,b]}
        incident={p:[1],a:[1],b:[1]}
        model={10:((0.,0.,0.),(0.,0.,1.),3.)}
        with patch.object(fan,'_cross_grid',return_value=({p:q},{})):
            records,done=fan._cross_proof([],xyz,{1:(10,16)},incident,model,2.306331,.0009963,.00059778,.048876)
        self.assertEqual(xyz[1][0],q)
        self.assertNotIn(p,incident)
        self.assertEqual(done,{p,q})
        return records[0]

    def test_closed_fan_bounds(self):
        rec=self.proof()
        self.assertLess(rec['radial_bound_mm'],.0009963)
        self.assertLess(rec['angular_bound_rad'],.048876)

    def test_excessive_angle(self):
        with self.assertRaises(ValueError):
            self.proof(theta=.049)

    def test_excessive_normal_motion(self):
        with self.assertRaises(ValueError):
            self.proof(theta=.04,change=.011)

    def test_inverted_fan(self):
        with self.assertRaises(ValueError):
            self.proof(height=.65)

    def test_coincidence(self):
        with self.assertRaises(ValueError):
            self.proof(change=0.,height=.5)

    def test_crossing_recipe_rejects_other_mesh(self):
        with self.assertRaises(ValueError):
            fan.optimize([[1,10,16,0.,0.,0.,1.,0.,0.,0.,1.,0.]],2.306331,axial=True,
                         oblique=True,edge_grid=True,dense=True,crossing=True,rim_data=({10:()},.0009963,.00059778),
                         plane_data={11:((0.,0.,0.),(0.,0.,1.))})

    def test_crossing_scope(self):
        types=['boss_or_top_plane']*2+['v_slot']+['filleted_slot']*2+['filleted_open_slot']*2
        rows=[dict(kind=k)for k in types]
        self.assertTrue(check.blend_set(rows))
        self.assertFalse(check.blend_set(rows[:-1]))
        row=dict(kind='v_slot',rule='XC-v_slot',axis=[0.,0.,1.],native=[
            dict(stage=dict(template='ms_cam_frame',subtype=s,native_sha256=check._SOURCE))
            for s in ('ZLEVEL_ROUGH','CONTOUR_PROFILE')])
        self.assertTrue(check.blend_match(row,row['native'][1]['stage']))
        self.assertFalse(check.blend_match(row,row['native'][0]['stage']))
        row['native'][0]['stage']['native_sha256']='other'
        self.assertFalse(check.blend_match(row,row['native'][1]['stage']))

if __name__=='__main__':
    unittest.main()
