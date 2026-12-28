"""Exact library records and independent builder/UF checks for the standalone NX tool audit."""
import hashlib,math
from pathlib import Path
import WorkbenchCsvTools as ct

def require(ok,msg):
    if not ok:raise ValueError(msg)

def direct(lib):
    for rec in lib.data['records']:
        key='%s:%d:%d'%(lib.ref['sha256'],rec['index'],rec['offset'])
        yield rec,lib.read_source(key)

def assembly_plan(row,selection):
    import WorkbenchHolders as hh,xc_tool_assembly as asm
    dim=row['dimensions_mm']
    return asm.prepare_assembly(tool_dimensions_mm=dim,stickout_mm=min(dim['FL']+5.,dim['L']),
        holder_offset_mm=0.,directory=str(hh.SOURCE),**selection)

def tool_fields(row,number):
    import xc_hole_tools as holes
    d=row['dimensions_mm']
    if 'angled_fields' in row:return row['angled_fields']
    if 'family' in row:return holes.fields_for(row,number)
    if 'chamfer' in row:return {}
    f=row['fields']
    return dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL'],TlCor1RadBuilder=d['R'],
        TlShankDiaBuilder=f['1B8']['value'] or d['D'],TlNumFlutesBuilder=f['2B8']['value'])

def expected_codes(row):
    if row.get('uf_codes'):return row['uf_codes']
    if 'family' in row:
        if row['codes']==[106,1,1]:return [2,0]
        if row['family']=='bore' and row['subtype']=='BORING_BAR_STD':return [2,15]
        return row['codes'][1:]
    return [1,5] if 'chamfer' in row else [1,1]

def inspect(part,nx,tool,row,number,plan):
    import complex_cam as cc,xc_assembly_binding as binding
    require(not row['reasons'] and tool.OwningPart.Tag==part.Tag and number>0,'无效刀具')
    ct.confirm(part,nx,tool,row,number)
    uf=nx.UF.UFSession.GetUFSession()
    codes=list(uf.Cutter.AskTypeAndSubtype(tool.Tag))
    require(codes==expected_codes(row),'刀型不符 '+str(codes))
    ints=[uf.Param.AskIntValue(tool.Tag,j) for j in (1038,1040,1041,1017)]
    require(ints[:3]==[number]*3,'刀号、长度补偿和半径补偿不一致 '+str(ints))
    require(ints[3]==row['fields']['2B8']['value'],'刃数不符')
    D,L,FL,R=[float(uf.Param.AskDoubleValue(tool.Tag,j)) for j in (1000,1001,1002,1005)]
    expect=row['dimensions_mm']
    require(math.dist([D,L,FL,R],[expect['D'],expect['L'],expect['FL'],row.get('ball_radius_mm',expect['R'])])<1.e-6,
        '刀具直径、刀长、刃长或半径不符')
    fields=tool_fields(row,number)
    factory=getattr(part.CAMSetup.CAMGroupCollection,row.get('builder')or 'CreateMillToolBuilder')
    with cc._core._builder(factory(tool)) as b:
        actual={k:getattr(b,k).Value for k in fields}
        for k,target in fields.items():
            require(abs(actual[k]-target)<1.e-6,'参数不符 '+k+' '+repr(actual[k])+' / '+repr(target))
        h=binding.profile_readback(b,plan)
    require(h['builder_readback_matches'] and h['plan_sha256']==plan['plan_sha256'],'刀柄轮廓未通过复核')
    return dict(name=tool.Name,tag=int(tool.Tag),selected_id=row['selected_id'],codes=codes,number=number,length_register=ints[1],
        radius_register=ints[2],flutes=ints[3],diameter=D,length=L,flute=FL,radius=R,
        native_fields=actual,holder=h['plan_sha256'],holder_readback=h['holder'],
        shank=h['shank'],straight_shank_diameter_mm=h['straight_shank_diameter_mm'],
        shank_extent_complete=h['shank_extent_complete'],source_records=h.get('source_records'))

def make(part,nx,row,prefix,plan):
    import complex_cam as cc,xc_assembly_binding as ab
    require(nx.Session.GetSession().IsBatch and part.PartUnits==nx.BasePart.Units.Millimeters,'仅限 NX 毫米副本')
    t,n=ct.create_tool(part,nx,row,prefix)
    ab.apply(part,part.CAMSetup,t,row,plan,cc)
    return inspect(part,nx,t,row,n,plan)
