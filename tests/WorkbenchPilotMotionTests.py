"""Small translated NX-style centreline programs, independent of customer files."""
import math

import pytest

import WorkbenchP4Motion as motion


def route(pattern='Spiral'):
    return dict(
        drill_op='DR',shoulder_op='SEAT',tool='bit',mill='endmill',
        tip_mm=1.8/math.tan(math.pi/3),
        pilot=dict(axis=[0,0,1],center=[1,2,10],diameter=3.6,depth=5.,face_tag=7),
        shoulder=dict(axis=[0,0,1],center=[1,2,10],diameter=6.,depth=2.,face_tag=8),
        seat_plan=dict(pattern=pattern,tool_diameter_mm=2.,radial_gap_mm=.8,layer_limit_mm=1.))


def program(pattern='Spiral'):
    lines=['TLDATA/MILL,2,0,75,0,0','MSYS/1,2,10,1,0,0,0,1,0',
           '$$ centerline data','RAPID','GOTO/0,0,10,0,0,1','FEDRAT/MMPM,150']
    if pattern!='Spiral':lines.append('GOTO/0,0,0')
    def arc(x,y,z,r,end,turns=''):
        lines.extend([f'CIRCLE/{x},{y},{z},0,0,-1,{r},.02,.5,2,0'+turns,
                      f'GOTO/{end[0]},{end[1]},{z}'])
    for i in (0,1):
        z=-1-i
        if pattern=='Spiral':
            if i:lines.append('RAPID')
            lines.append(f'GOTO/0,0,{z}')
            arc(1,0,z,1,(2,0))
        else:
            r=2. if pattern=='Helical' else .65
            count=1/(2*math.pi*r*math.tan(math.radians(1.)))
            theta=2*math.pi*count
            a,b=round(math.cos(theta),6),round(math.sin(theta),6)
            arc(r*a/2,-r*b/2,-i,r/2,(r*a,-r*b))
            arc(0,0,z,r,(r,0),',TIMES,'+str(math.ceil(count)))
            if r<2:
                arc((r+2)/2,0,z,(2-r)/2,(2,0))
        for point in ((0,2),(-2,0),(0,-2),(2,0)):
            arc(0,0,z,2,point)
        arc(1,0,z,1,(0,0))
    return lines+['RAPID','GOTO/0,0,10','END-OF-PATH']


@pytest.mark.parametrize('pattern',['Spiral','Helical','HelicalAndSpiral'])
def test_orbits_and_pitch(pattern):
    result=motion.seat_motion(program(pattern),route(pattern))
    assert result['layers']==result['closed_orbits']==2
    assert result['annulus_by_orbit'] and result['depth_mm']==2.
    if pattern=='Spiral':
        assert not result['pitch_mm'] and result['radial_gap_mm']==pytest.approx(.8)
    else:
        radius=2. if pattern=='Helical' else .65
        assert result['pitch_mm']==pytest.approx([math.tau*radius*math.tan(math.pi/180)]*2)
        assert result['angles_deg']==pytest.approx([1.]*2)


@pytest.mark.parametrize('fault',['diameter','off_axis','tool_r','no_tip_depth','tilt','frame','broken',
                                  'partial','no_exit','no_entry','no_gap','layer','reverse','floor',
                                  'stock','rapid_arc','finite','ambiguous'])
def test_reject_corrupt_seat(fault):
    r=route()
    p=program()
    if fault=='diameter':r['shoulder']['diameter']=6.01
    if fault=='off_axis':r['pilot']['center'][0]+=.001
    if fault=='tool_r':p[0]='TLDATA/MILL,2,.05,75,0,0'
    if fault=='no_tip_depth':r['pilot']['depth']=2.9
    if fault=='tilt':p[4]='GOTO/0,0,10,1,0,0'
    if fault=='frame':p[1]='MSYS/1,2,11,1,0,0,0,1,0'
    if fault=='broken':del p[9:11]
    if fault=='partial':del p[-7:-5]
    if fault=='no_exit':del p[-2]
    if fault=='no_entry':p[6]='GOTO/.01,0,-1'
    if fault=='no_gap':
        r['pilot']['diameter']=2.
        r['seat_plan']['radial_gap_mm']=0.
    if fault=='layer':r['seat_plan']['layer_limit_mm']=.95
    if fault=='reverse':p[9]=p[9].replace(',0,0,-1,2,',',0,0,1,2,')
    if fault=='floor':r['shoulder']['depth']=2.001
    if fault=='stock':p[6]='GOTO/0,0,-1.1'
    if fault=='rapid_arc':p.insert(9,'RAPID')
    if fault=='finite':p[4]='GOTO/NaN,0,10,0,0,1'
    if fault=='ambiguous':p.append(p[1])
    with pytest.raises(ValueError):motion.seat_motion(p,r)


@pytest.mark.parametrize('pattern',['Helical','HelicalAndSpiral'])
@pytest.mark.parametrize('fault',['turns','missing','radius','swap'])
def test_unproven_helix(pattern,fault):
    p=program(pattern)
    i=next(i for i,l in enumerate(p) if ',TIMES,' in l)
    r=route(pattern)
    if fault=='turns':p[i]=p[i].split(',TIMES,')[0]+',TIMES,2'
    if fault=='missing':p[i]=p[i].split(',TIMES,')[0]
    if fault=='radius':p[i]=p[i].replace(',.02,', '1,.02,')
    if fault=='swap':r['seat_plan']['pattern']='Spiral'
    with pytest.raises(ValueError):motion.seat_motion(p,r)


def test_prior_drill_from_whole_program(tmp_path):
    r=route()
    dr=dict(r['pilot'],explicit_nx_drill=True,approach_mm=2,clearance_abs=20)
    def stage(name,seg,sub):
        return dict(stage=dict(subtype=sub),attempts=[dict(name=name,retained=True,segment=seg)])
    def cutter(name,key,d):
        return dict(name=name,source_id=key,parameters=dict(TlDiameterBuilder=d,TlFluteLnBuilder=20),
                    assembly=dict(native_verified=True,builder_readback_matches=True,holder=dict(sections=[{}])))
    st=dict(rows=[dict(native=[stage('DR',dr,'DRILLING'),stage('SEAT',r['shoulder'],'HOLE_MILLING')])],
            fixture=dict(gap_mm=6.),tools=[cutter('DRILL','bit',3.6),cutter('MILL','endmill',2.)],
            multiside=dict(port_routes={'hole':r}))
    pilot=['TOOL PATH/DR,TOOL,DRILL','TLDATA/DRILL,MILL,3.6,0,70,120,20',
           'MSYS/1,2,10,1,0,0,0,1,0','RAPID','GOTO/0,0,10,0,0,1','FEDRAT/MMPM,150',
           'GOTO/0,0,2','GOTO/0,0,-5','GOTO/0,0,2','RAPID','GOTO/0,0,10','END-OF-PATH']
    seat=['TOOL PATH/SEAT,TOOL,MILL']+program()
    def check(lines):
        f=tmp_path/'test.cls'
        f.write_text('\n'.join(lines),encoding='ascii')
        return motion.inspect(f,st,[0,0,0,12,12,10])
    good=check(pilot+seat)
    assert good['unresolved']==[]
    assert good['operations']['SEAT']['seat_motion']['closed_orbits']==2
    assert check(seat+pilot)['unresolved']==['SEAT']
    assert check(seat)['unresolved']==['SEAT']
    for idx,line in [(1,pilot[1].replace('3.6','3.5')),(1,pilot[1].replace('120','140')),
                     (7,'GOTO/0,.1,-5'),(7,'GOTO/0,0,-4')]:
        bad=pilot.copy()
        bad[idx]=line
        assert 'SEAT' in check(bad+seat)['unresolved']
    del r['seat_plan']
    assert 'seat_motion' not in check(seat)['operations']['SEAT']
