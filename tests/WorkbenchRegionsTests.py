"""Regression coverage for the bounded orthogonal NX region compiler."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import WorkbenchRegions as compiler
import WorkbenchPassages as outlets


def plane(tag,axis,side=1):
    n=[0,0,0]
    n[axis]=side
    b=[0,0,0,100,50,20]
    b[axis]=b[axis+3]=b[axis+(3 if side==1 else 0)]
    return dict(tag=tag,normal=n,bounds=b,uf_type=22)


def sample():
    faces=[plane(1,0),plane(2,0,-1),plane(3,1),plane(4,1,-1),
           plane(5,2),plane(6,2,-1),dict(tag=7,uf_type=16),dict(tag=8,uf_type=16)]
    features=[
        dict(kind='exterior',level='REF',dimensions=dict(base_face_tag=6),face_tags=[5]),
        dict(kind='rounded_rectangular_pocket',level='P1',dimensions={},face_tags=[7],
             stages=[dict(process_type='503')],state='csv'),
        dict(kind='radial_through_bore',level='P4',dimensions=dict(access_axis=[-1,0,0]),face_tags=[8])]
    return dict(config=dict(automatic_hole_method='mixed',automatic_rough_family='mixed',
                            setup_binding=dict(blank=dict(kind='auto_block',bounds=[-1,-1,0,101,51,21]))),
                analysis=dict(body_tag=10,units='mm',bounds=[0,0,0,100,50,20],size=[100,50,20],faces=faces),
                process_lookup=dict(items=features,tool_library='library'))


class RegionTests(unittest.TestCase):
    def test_surface_groups_follow_shared_edges_not_proximity(self):
        faces={k:dict(bounds=[k],edge_tags=e) for k,e in enumerate(
            [[1,2],[7,8],[2,4],[4,9],[8,12]])}
        self.assertEqual(list(compiler.surface_groups([2,3,4,0,1],faces)),[[0,2,3],[1,4]])
        self.assertEqual(list(compiler.surface_groups([0,3],faces)),[[0],[3]])

    @patch("WorkbenchBracket.select_mill",return_value=dict(dimensions_mm=dict(D=8.)))
    def test_enclosed_side_requires_continuous_accessible_ring(self,mill):
        faces={}
        for k in range(8):
            f=dict(tag=k,edge_tags=[k,(k+1)%8,k+10,k+20],
                   bounds=[10,30,3,90,50,17])
            if k%2:
                f.update(uf_type=16,direction=[0,1,0],radius=5.)
            else:
                axis,sign={0:(2,1),2:(0,-1),4:(2,-1),6:(0,1)}[k]
                normal=[0,0,0]
                normal[axis]=sign
                f['bounds'][axis+(3 if sign>0 else 0)]=f['bounds'][axis+(0 if sign>0 else 3)]
                f.update(uf_type=22,normal=normal)
            faces[k]=f
        faces[8]=dict(tag=8,uf_type=22,normal=[0,1,0],bounds=[10,30,3,90,30,17],edge_tags=list(range(10,18)))
        faces[9]=dict(tag=9,uf_type=22,normal=[0,1,0],bounds=[0,50,0,100,50,20],edge_tags=list(range(20,32)))
        item=dict(feature_id='f',face_tags=[0],dimensions=dict(seed_face_tags=[0]))
        test=lambda a:compiler.enclosed_side_pocket(item,a,[0,0,0,100,50,20],'library')
        slot=test(faces)
        self.assertEqual((slot['axis'],slot['tags']),((0,1,0),list(range(9))))
        mill.assert_called_once_with('library',21,9.5,True)
        # The same four-sided mouth on each horizontal side, with translated bounds.
        for swap,sign in ((False,-1),(True,-1),(True,1)):
            def change(x,y,z):
                return [sign*y,x,z] if swap else [x,sign*y,z]
            def box(bounds):
                lo,hi=change(*bounds[:3]),change(*bounds[3:])
                return [f(a,b)+c for f in (min,max) for a,b,c in zip(lo,hi,(23.,-13.,4.))]
            copy=deepcopy(faces)
            for v in copy.values():
                v['bounds']=box(v['bounds'])
                for field in ('normal','direction'):
                    if field in v:v[field]=change(*v[field])
            with self.subTest(swap=swap,sign=sign):
                actual=compiler.enclosed_side_pocket(item,copy,box([0,0,0,100,50,20]),'library')
                self.assertEqual(tuple(change(0,1,0)),actual['axis'])
                self.assertEqual(actual['depth'],20.)
                self.assertEqual(actual['tags'],slot['tags'])
        for k,change in [(3,dict(radius=4)),(5,dict(direction=[1,0,0])),
                         (9,dict(edge_tags=list(range(21,32)))),(0,dict(edge_tags=[0,1,10,11])),
                         (2,dict(bounds=[90,30,3,90,48,17]))]:
            altered=faces.copy()
            altered[k]=dict(faces[k],**change)
            self.assertIsNone(test(altered))

    def test_two_top_lands_do_not_clear_an_incomplete_slot(self):
        faces=[dict(tag=k,uf_type=22,normal=[0,0,1],bounds=b,edge_tags=list(range(k*4,k*4+4)))
               for k,b in enumerate(([0,0,20,40,50,20],[50,0,20,100,50,20],[40,0,12,50,50,12]))]
        faces.extend([dict(tag=3,uf_type=22,normal=[1,0,0],edge_tags=[0,8,55,56]),
                      dict(tag=4,uf_type=22,normal=[-1,0,0],edge_tags=[4,9,59,60])])
        for k in range(5,10):
            faces.append(dict(plane(k,1),edge_tags=[]))
        items=[dict(kind='boss_or_top_plane',level='P5',state='suggestion',stages=[],feature_id=str(i),
                    dimensions=dict(seed_face_tags=[i])) for i in (0,1)]
        items.append(dict(kind='open_pocket',state='csv',dimensions=dict(seed_face_tags=[2]),face_tags=[2,3,4]))
        plan=dict(process_lookup=dict(items=items),analysis=dict(faces=faces,bounds=[0,0,0,100,50,20]))
        self.assertEqual(compiler.slot_lands(plan),{'0','1'})
        faces[3]['edge_tags'].remove(8)
        self.assertFalse(compiler.slot_lands(plan))

    @patch("WorkbenchBracket.select_mill",return_value=dict(dimensions_mm=dict(D=12.0)))
    def test_unseen_dimensions_and_incomplete_plans(self,mill):
        r=sample()
        job=compiler.plan(r)
        self.assertEqual(job['axes'],[compiler.Z,(-1,0,0)])
        self.assertEqual(job['walls'],[1,2,3,4])
        self.assertEqual(mill.call_args_list[0].args,('library',21,20.,False))
        for change in (
                lambda a: a['analysis']['faces'].append(dict(uf_type=16,tag=9)),
                lambda a: a['analysis']['faces'].__setitem__(1,plane(2,0)),
                lambda a: a['process_lookup']['items'][2]['dimensions'].update(access_axis=[.6,0,.8]),
                lambda a: a['process_lookup']['items'][1].update(kind='through_slot'),
                lambda a: a['process_lookup']['items'][1].update(state='missing'),
                lambda a: a['process_lookup']['items'][2].update(thread_data={'pitch':1.5}),
                lambda a: a['config'].update(face_policy={'protect':[5]}),
                lambda a: a['config']['setup_binding']['blank'].update(kind='custom')):
            altered=deepcopy(r)
            change(altered)
            self.assertIsNone(compiler.plan(altered))

    def test_clear_caps_but_solid_bridge_or_clipped_corner(self):
        slot=dict(axis=[0,0,1],diameter=10,center=[0,0,8],end_center=[30,0,8],feature_id='slot')
        side=[[0,5,0],[30,5,0],[30,5,-10]]
        def test(mesh):
            return outlets.check(mesh,slot,.06)
        self.assertTrue(test(side)['passed'])
        # Both ends are clear. A transverse foil still blocks the centre.
        self.assertEqual(test(side+[[12,-7,0],[12,8,0],[16,10,0]])['clear_diameter_mm'],0)
        self.assertFalse(test(side+[[24,4.8,0],[25,8,0],[26,8,0]])['passed'])
        self.assertFalse(test(side+[[-3,1,0],[-3,2,0],[-4,1,0]])['passed'])
        with self.assertRaises(ValueError):
            outlets.check(side,dict(slot,end_center=[0,0,2]),.06)

    def test_cavity_recut_requires_the_source_floor_and_zero_allowances(self):
        before=dict(area=[5],part=[12],walls_only=False,auto_wall=True,bottom_offset=0.)
        after=dict(area=[5],part=[12],part_stock=0.,side_stock=0.,floor_stock=0.,below=0.)
        tags=list(range(9))
        self.assertTrue(compiler.cavity_matches(before,after,tags))
        for k in ('part_stock','side_stock','floor_stock','below'):
            with self.subTest(k=k):
                self.assertFalse(compiler.cavity_matches(before,dict(after,**{k:.01}),tags))
        self.assertFalse(compiler.cavity_matches(before,dict(after,area=[7]),tags))
        self.assertFalse(compiler.cavity_matches(before,dict(after,part=[13]),tags))
        self.assertFalse(compiler.cavity_matches(before,after,tags[1:]))
        self.assertFalse(compiler.cavity_matches(dict(before,auto_wall=False),after,tags))

    def test_group_drills_without_reordering_each_hole(self):
        def row(i):
            return dict(kind='through_bore',axis=[0,0,1],id=i,
                        native=[dict(stage=dict(subtype=s)) for s in ('spot','drill')])
        rows=[row(4),row(2)]
        seq=compiler.primary_chains(rows,True)
        self.assertEqual([(r['id'],s[0]['stage']['subtype']) for r,s in seq],
                         [(4,'spot'),(2,'spot'),(4,'drill'),(2,'drill')])
        self.assertEqual(compiler.primary_chains(rows,False),[(r,r['native'])for r in rows])

    def test_finish_requires_same_geometry_valid_replay_and_scan(self):
        path=dict(feature='a',tool='endmill',retained=True,length=3.,
                  gouge=dict(completed=True,native_status='Checked',check_scope=dict(holder_requested=True),
                             diagnostics=dict(execution_observed=True,codes=[])))
        geometry=dict(area=[5],part=[1],walls=[4],auto_wall=True,walls_only=False)
        source=dict(path,name='src',actual=dict(geometry,side_stock=.05,floor_stock=.01))
        finish=dict(path,name='rest',derived_from='src',
                    actual=dict(geometry,side_stock=0,floor_stock=0,bottom_offset=0))
        state=dict(regions=dict(walls=[4]),final_verification='cleanup',operations=['src','rest'],
                   auxiliary=[finish],planar_recut=dict(status='clear',final=[0,0]),
                   cleanup=dict(motion=dict(unresolved=[],operations=dict(rest=dict(clear=True)))))
        self.assertTrue(compiler.closes_allowance(state,source))
        for change in (
                lambda a:a['auxiliary'][0]['actual'].update(area=[6]),
                lambda a:a['auxiliary'][0]['actual'].update(side_stock=.01),
                lambda a:a['auxiliary'][0]['gouge']['diagnostics'].update(codes=['warning']),
                lambda a:a['planar_recut'].update(status='review'),
                lambda a:a['planar_recut'].update(final=[0,1]),
                lambda a:a['cleanup']['motion']['operations']['rest'].update(clear=False),
                lambda a:a['operations'].reverse()):
            altered=deepcopy(state)
            change(altered)
            self.assertFalse(compiler.closes_allowance(altered,source))

    def test_pending_radial_feature_does_not_block_primary_check(self):
        import tempfile
        from pathlib import Path
        from contextlib import ExitStack

        # Stop at the first side setup. No NX functions run in this unit test.
        r=sample()
        state=dict(rows=[dict(kind='radial_through_bore',status='PLANNED',
                              dimensions=dict(depth_mm=30,diameter_mm=20))],
                   operations=[],stock=True,csv_frame=dict(steps=[]),
                   original=dict(motion=dict(unresolved=[])))
        job=dict(rough={},finish={},reliefs=[],ball=None,surfaces=[],axes=[compiler.Z,(-1,0,0)],slots=[],walls=[],top=[])
        r['config'].update(finish_allowance=.2,mcs_origin=[0,0,0])
        ctx=dict(tool_readback=[],bounds=[],body=1,cfg=r['config'])
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            for name,ret in [('WorkbenchOriginal.prepare',[]),('WorkbenchP4.context',ctx),
                             ('WorkbenchRegionPlan.project',({},{})),('WorkbenchRegionPlan.seal',None),
                             ('WorkbenchRegionPlan.bind_guard',None),
                             ('WorkbenchP4.virtual_base',None),('WorkbenchP4.verify',None),
                             ('WorkbenchP4.cylinders',[]),('WorkbenchCsvFrame.append',None),
                             ('WorkbenchBracket.select_mill',dict(dimensions_mm=dict(D=12.))),
                             ('WorkbenchOriginal._generate_primary',None),('WorkbenchRegions.scans',[]),
                             ('WorkbenchRegions.source_entries',[])]:
                stack.enter_context(patch(name,return_value=ret))
            stack.enter_context(patch('WorkbenchOriginal.orient',side_effect=RuntimeError('reached side')))
            with self.assertRaisesRegex(RuntimeError,'reached side'):
                compiler.execute(None,None,r,Path(tmp),state,job,[],{})
            self.assertEqual(state['rows'][0]['status'],'PLANNED')
