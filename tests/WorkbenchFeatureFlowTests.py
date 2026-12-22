"""Regression cases for the downloaded NX workbench, without a running UI."""
import copy
import json
import math
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import patch,Mock

import xc_feature_recognition as fr
import xc_native_features as nf
import xc_nx_regions as nr
import xc_setup_binding as sb
import xc_part_autocam_ui as ui
import WorkbenchAutoCam as auto


def two_patches():
    a=dict(units='mm',body_tag=12,bounds=[0,0,0,2,1,1],faces=[],edges=[])
    for t in (1,2):
        a['faces'].append(dict(tag=t,edge_tags=[],point=[t-1,0,1],normal=[0,0,1],
                               bounds=[t-1,0,1,t,1,1],uf_type=22))
    for i,(tags,p,q) in enumerate([
        ([1,3],(0,0),(1,0)),([1,2],(1,0),(1,1)),([1,4],(1,1),(0,1)),
        ([1,5],(0,1),(0,0)),([2,6],(1,0),(2,0)),([2,7],(2,0),(2,1)),
        ([2,8],(2,1),(1,1))],10):
        if tags[1]>2:a['faces'].append(dict(tag=tags[1],edge_tags=[],normal=[1,0,0],uf_type=22))
        for t in tags:a['faces'][t-1]['edge_tags'].append(i)
        a['edges'].append(dict(tag=i,linear=True,circular=False,body_tag=12,face_tags=tags,
                               vertices=[[*p,1],[*q,1]]))
    group=[dict(seed_face_tags=[t],boundary=fr.analyze_face_boundary(a,t)) for t in (1,2)]
    return a,dict(extensions=dict(horizontal_regions=group))


class FeatureFlow(unittest.TestCase):
    def test_control_polygon(self):
        points=[[0,0,0],[4,0,0]]
        knots=[0,0,0,1,1,0,0,1,3,0,0,1,4,0,0,1]
        self.assertTrue(nf._straight_spline(points,4,knots))
        self.assertTrue(nf._straight_spline(points[::-1],4,knots))
        for i,value in [(5,.001),(6,float('nan')),(8,.1),(7,0),(12,3.9)]:
            bad=knots[:];bad[i]=value
            self.assertFalse(nf._straight_spline(points,4,bad))
        self.assertFalse(nf._straight_spline(points,4.1,knots))

    def test_split_circle_and_overlap(self):
        a=dict(kind='arc',start=[1,0],end=[-1,0],radius=1,center=[0,0],sweep=math.pi)
        b=dict(a,start=[-1,0],end=[1,0])
        self.assertEqual(len(fr._intersections(a,b)),2)
        self.assertIsNone(fr._intersections(a,dict(b,sweep=-math.pi)))
        self.assertIsNone(fr._intersections(a,dict(b,kind='circle',sweep=math.tau)))
        self.assertIsNone(fr._intersections(a,dict(b,radius=1.000001)))

    def test_split_plane_retains_real_face_ids(self):
        a,g=two_patches()
        before=copy.deepcopy(a)
        items=[]
        self.assertEqual(nr.recover_planes(a,g,items,{'frame':{}},{}),['PLANE_1_2'])
        self.assertEqual(items[0]['face_tags'],[1,2])
        self.assertEqual(items[0]['kind'],'top_region')
        self.assertFalse(items[0]['execution_ready'])
        self.assertEqual(a,before)
        self.assertFalse(nr.recover_planes(a,g,items,{'frame':{}},{}))

    def test_open_unowned_or_ambiguous_geometry_cannot_be_sewn(self):
        a,g=two_patches()
        self.assertFalse(nr.recover_planes(a,g,[dict(face_tags=[2])],{'frame':{}},{}))
        a['edges'][0]['vertices'][0][1]=.1
        self.assertFalse(nr.recover_planes(a,g,[],{'frame':{}},{}))
        a,g=two_patches()
        a['edges'][1]['body_tag']=42
        self.assertFalse(nr.recover_planes(a,g,[],{'frame':{}},{}))

    def test_six_sides_and_floating_point_error(self):
        target=[-2,-3,-4,7,8,9]
        sb.verify_envelope([v+1.e-10 for v in target],target)
        for i,label in enumerate(('X-','Y-','Z-','X+','Y+','Z+')):
            blank=target[:];blank[i]+=.02 if i<3 else -.02
            with self.assertRaises(ValueError) as issue:sb.verify_envelope(blank,target)
            self.assertIn(label+' 少 0.02',str(issue.exception))

    def test_explicit_target_with_visible_blank_and_third_body(self):
        def body(tag):return Obj(Tag=tag,IsSolidBody=True,IsBlanked=False,Layer=1,IsOccurrence=False)
        p=Obj(Bodies=[body(1),body(2)],Layers=Obj(GetState=lambda layer:layer))
        nx=Obj(Layer=Obj(State=Obj(Hidden=3)))
        binding=dict(body=dict(tag=1),blank=dict(kind='geometry',body=dict(tag=2)))
        self.assertEqual(sb.selected_target(p,nx,binding).Tag,1)
        p.Bodies.append(body(3))
        with self.assertRaises(ValueError):sb.selected_target(p,nx,binding)
        p.Bodies[-1].Layer=3
        self.assertEqual(sb.selected_target(p,nx,binding).Tag,1)
        p.Bodies[0].IsBlanked=True;p.Bodies[-1].Layer=1
        with self.assertRaises(ValueError):sb.selected_target(p,nx,binding)

    def test_empty_primary_matches_still_runs_lookup(self):
        q=dict(template_matches=[],status='template_review',ok=False,operations=[])
        api=Mock();api.invoke.return_value=json.dumps(q)
        with patch.object(auto,'resources',return_value={}),patch.object(auto,'setup_values',return_value={}), \
             patch('WorkbenchCsvPilot.capture'),patch('WorkbenchCsvBlind.capture'), \
             patch('WorkbenchCsvBoreMill.capture'),patch('WorkbenchIslands.capture'), \
             patch('WorkbenchMatch.search',return_value={'items':[]}) as lookup:
            r=json.loads(auto.BoundApi(api,None,{},None,None,{},{}).invoke('plan','{}'))
        lookup.assert_called_once()
        self.assertFalse(r['ok'])
        self.assertFalse(r['operations'])

    def test_diagnostic_lists_broken_seed_and_independent_transitions(self):
        bad=dict(seed_face_tags=[200],boundary=dict(status='unknown',
                 diagnostics=[dict(edge_tag=201,reason='unsupported_or_conflicting_curve_type')]))
        r=dict(automatic_features=dict(extensions=dict(horizontal_regions=[bad])),
               nx_feature_recognition=dict(status='ok',face_inventory=dict(transition_only=[3,4]),
                    regions=[dict(axis='+Z',face_tags=[2],types=['FLOOR'],link='unassigned')]))
        lines=' '.join(ui.plan_diagnostics(r))
        for token in ('面 200','边 201','面组待核对 · 2','独立过渡面 · 3、4'):self.assertIn(token,lines)
        self.assertNotIn('生成成功',lines)

    def test_gateway_switch_initializes_the_loaded_setup_once(self):
        import WorkbenchLive as live
        part=Obj(Tag=22,CAMSetup=Obj(Tag=31))
        session=Mock(IsBatch=False,ApplicationName='UG_APP_GATEWAY',Parts=Obj(Work=part))
        session.IsCamSessionInitialized.side_effect=[False,True]
        self.assertEqual(live.enter_cam(session,part).Tag,31)
        session.ApplicationSwitchImmediate.assert_called_once_with('UG_APP_MANUFACTURING')
        session.CreateCamSession.assert_called_once_with()

    def test_batch_never_switches_app_or_assumes_a_workpiece(self):
        import WorkbenchLive as live
        part=Obj(Tag=22,CAMSetup=None)
        session=Mock(IsBatch=True,Parts=Obj(Work=part))
        session.IsCamSessionInitialized.return_value=True
        with self.assertRaisesRegex(ValueError,'WORKPIECE'):live.enter_cam(session,part)
        session.ApplicationSwitchImmediate.assert_not_called()
        session.CreateCamSession.assert_not_called()
