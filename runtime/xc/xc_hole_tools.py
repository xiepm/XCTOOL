"""Source numeric UF families and strict geometry for native hole tools.

Type0 is decoded using the stored UF type/subtype, not names. Recovered
tool_describe_BBFB0 and NX2412 uf_cutter.h are the mapping evidence. Missing
thread dimensions are never inferred from labels such as M6*1.
"""
import hashlib
import math
import re
from pathlib import Path
import xc_tool_presets as presets
from ms_tool_library_reader import parse_bytes

VERSION='0.1.0-phase23'
FAMILIES={
    'drill':dict(codes=(0,2,0),subtype='STD_DRILL',builder='CreateDrillStdToolBuilder'),
    'ream':dict(codes=(0,2,6),subtype='REAMER',builder='CreateDrillReamerToolBuilder'),
    'bore':dict(codes=(0,2,5),template='xc_ms_base_v1',subtype='BORING_BAR',builder='CreateDrillBoreToolBuilder'),
    'tap':dict(codes=(0,2,8),subtype='TAP',builder='CreateDrillTapToolBuilder'),
    'countersink':dict(codes=(0,2,2),subtype='COUNTER_SINK',builder='CreateDrillCtskToolBuilder'),
    'thread_mill':dict(codes=(0,2,10),subtype='THREAD_MILL',builder='CreateDrillThreadMillToolBuilder'),
}


def _finite(value,label,positive=False):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or (positive and value<=0):
        raise ValueError('Invalid '+label)
    return float(value)


def catalog(source_path=None):
    path=Path(source_path or presets.SOURCE)
    raw=path.read_bytes();parsed=parse_bytes(raw,str(path));rows=[]
    for r in parsed['records']:
        codes=tuple(x['value'] for x in r['integers_a'])
        family=next((k for k,v in FAMILIES.items() if codes==v['codes']),None)
        if codes==(106,1,1) and r.get('legacy',{}).get('version')==1:family='drill'
        if codes==(108,2,8):family='tap'
        if family is None:continue
        f=r['fields_by_memory_offset'];v={k:x['value'] for k,x in f.items()}
        dims=dict(D=v['1B0'],R=v['1D0'],L=v['268'],FL=v['2B0'])
        reasons=[]
        for k,x in dims.items():
            if not math.isfinite(x) or x<0 or (k!='R' and x==0):reasons.append('INVALID_'+k)
        if dims['L']<dims['FL']:reasons.append('LENGTH_BELOW_FLUTE')
        if dims['R']!=0:reasons.append('UNQUALIFIED_HOLE_CORNER_RADIUS')
        if not isinstance(v['2B8'],int) or v['2B8']<=0:reasons.append('INVALID_FLUTE_COUNT')
        if family=='drill' and not 0<v['230']<180:reasons.append('INVALID_POINT_ANGLE')
        if family in ('tap','thread_mill') and not v['2A8']>0:reasons.append('MISSING_THREAD_PITCH')
        if family=='tap':reasons.append('TAP_NOMINAL_DIAMETER_NOT_ESTABLISHED')
        fields={key:dict(offset=f[key]['offset'],value=f[key]['value'])
                for key in ('1B0','1B8','1D0','228','230','240','248','250','260','268','2A8','2B0','2B8','2F0')}
        identity='%s:%d:%d'%(parsed['sha256'],r['index'],r['offset'])
        rows.append(dict(id=identity,selected_id=identity,index=r['index'],offset=r['offset'],
            name=r['name']['value'],source=str(path),sha256=parsed['sha256'],family=family,
            type_code=codes[0],native_type=codes[1],native_subtype=codes[2],codes=list(codes),
            dimensions_mm=dims,fields=fields,template=FAMILIES[family].get('template','hole_making'),
            subtype=FAMILIES[family]['subtype'],builder=FAMILIES[family]['builder'],
            source_units=None,interpretation_units='mm',reasons=reasons,
            holder_verified=False,original_semantics_complete=False))
        # A measured copy changes the library hash even when both original bars
        # stay byte-for-byte identical. Qualify the complete record, not a name.
        if family=='bore' and parsed['version_word']['value']==6 and hashlib.sha256(
                raw[r['offset']:r['end_offset']]).hexdigest() in (
                '849023958b0d47cc0da6b9c4b0eac9da0f8e8c603c3a2d722c02133ae925f6cf',
                '7bcf17185b757e4707c2e218986a5a74003078a51a45221513cbb1fa1b446a5b'):
            # The legacy BORING_BAR instantiates as UF 2/0 (a standard drill).
            # NX 2412 uses 2/15 for the straight standard bar. Keep the source codes.
            if (r['strings_a'][0]['value']!='BORING_BAR' or dims['D'] not in (20.,30.) or
                v['1B8']!=dims['D']-1. or dims['FL']!=1. or dims['L']!=50. or v['2B8']!=4):
                raise ValueError('Unqualified boring bar profile')
            rows[-1].update(template='hole_making',subtype='BORING_BAR_STD',builder='CreateDrillBoringBarTool')
    return dict(version=VERSION,source=str(path),sha256=parsed['sha256'],tools=rows)


def check_drill_label(name,diameter):
    # A plain diameter label can veto automatic use, never override the recorded geometry.
    m=re.fullmatch(r'(?:ZT?|DR|D)([0-9]+(?:\.[0-9]+)?)',name,re.I)
    if m and not abs(float(m[1])-diameter)<.00001:
        raise ValueError('钻头 %s 的名称与库内直径 %g mm 不一致，请核对原记录'%(name,diameter))

def spot_designation(name):
    # Only the named spot operation is evidenced for ZXZ in the original hole tables.
    return name.strip().upper()=='ZXZ'

def select(family,diameter,required_flute_mm,*,source_path=None,source_id=None,drill_use=None):
    if drill_use is not None and (family!='drill' or drill_use!='spot' or source_path is None):
        raise ValueError('Spot use requires an explicit library and drill family')
    if family not in FAMILIES:raise ValueError('Unknown hole tool family')
    diameter=_finite(diameter,'diameter',True);reach=_finite(required_flute_mm,'required_flute',True)
    data=catalog(source_path);candidates=[]
    for row in data['tools']:
        if row['family']!=family:continue
        reasons=list(row['reasons']);d=row['dimensions_mm']
        if family=='drill':
            if drill_use=='spot':
                if not (spot_designation(row['name']) and row['codes']==[0,2,0] and row['fields']['230']['value']==90.):
                    reasons.append('SPOTTING_USE_NOT_CONFIRMED')
            elif spot_designation(row['name']):
                reasons.append('SPOTTING_DRILL_ONLY')
            try:check_drill_label(row['name'],d['D'])
            except ValueError:reasons.append('DRILL_LABEL_DIAMETER_CONFLICT')
        if abs(d['D']-diameter)>1.e-6:reasons.append('DIAMETER_MISMATCH')
        if family=='countersink':
            angle=180.-2.*row['fields']['250']['value']
            if not 0.<angle<180.:reasons.append('INVALID_COUNTERSINK_ANGLE')
        if family=='bore':
            shank=row['fields']['1B8']['value']
            if not 0<shank<d['D']-1.e-6:reasons.append('BORING_SHANK_NOT_CLEAR_OF_BORE')
            if d['L']<reach:reasons.append('BORING_TOOL_BELOW_REACH')
        elif d['FL']+1.e-7<reach:reasons.append('FLUTE_BELOW_REACH')
        if source_id is not None and row['id']!=source_id:reasons.append('NOT_EXPLICIT_TOOL_ID')
        candidates.append(dict(row,reasons=reasons,eligible=not reasons))
    eligible=[r for r in candidates if r['eligible']]
    # A proven original key is required for manual disambiguation.
    selected=min(eligible,key=lambda r:(r['dimensions_mm']['L'],r['index'])) if eligible else None
    if selected and family=='countersink':
        selected=dict(selected,countersink_included_angle_deg=180.-2.*selected['fields']['250']['value'])
    return dict(ok=selected is not None,status='selected' if selected else 'no_eligible_tool',
        family=family,selected=selected,selected_id=selected['id'] if selected else None,
        source=data['source'],sha256=data['sha256'],candidates=candidates,
        required_flute_mm=reach,diameter_mm=diameter,
        selection_policy='independent exact diameter/reach; shortest valid tool then source order',
        original_priority_recovered=False,errors=[] if selected else ['NO_ELIGIBLE_'+family.upper()])


def fields_for(selected,number):
    d=selected['dimensions_mm'];f={k:v['value'] for k,v in selected['fields'].items()}
    values=dict(TlDiameterBuilder=d['D'],TlHeightBuilder=d['L'],TlFluteLnBuilder=d['FL'],
        TlShankDiaBuilder=f['1B8'] if f['1B8']>0 else d['D'],
        TlNumFlutesBuilder=f['2B8'],TlNumberBuilder=number,TlAdjRegBuilder=number)
    if selected['family']=='drill':values['TlPointAngBuilder']=f['230']
    if selected['family']=='ream':
        values.update(TlTipLengthBuilder=f['228'],TlTaperAngBuilder=f['248'],TlTaperDiaDistBuilder=f['260'])
    if selected['family']=='bore':
        values.update(TlCor1RadBuilder=f['1D0'],TlTipDiameterBuilder=0.,TlTipLengthBuilder=0.)
        if selected['subtype']=='BORING_BAR_STD':
            # No relief is specified. Test the straight shank envelope, not the
            # template's 4.2 mm relief, which exceeds the source radial clearance.
            values.update(ReliefWidth=0.)
    if selected['family']=='tap':
        import xc_tap_route
        values.update(xc_tap_route.fields(selected))
        values['TlShankDiaBuilder']=d['D']
    if selected['family']=='countersink':
        import xc_countersink_route
        values.update(xc_countersink_route.tool_fields(selected))
    if selected['family']=='thread_mill':
        import xc_threadmill_route
        proof=xc_threadmill_route.fresh_tool(selected,for_assembly=True)
        values['TlPitchBuilder']=proof['pitch_mm']
    return values


def create(part,setup,nx,selected,name,number,core):
    if selected['reasons']:raise core.Unsupported('Rejected source tool: '+str(selected['reasons']))
    if hashlib.sha256(Path(selected['source']).read_bytes()).hexdigest()!=selected['sha256']:
        raise core.Unsupported('Hole library changed after planning')
    if selected['subtype']=='BORING_BAR_STD':
        template=(Path(__import__('os').environ.get('UGII_BASE_DIR',''))/'MACH/resource/template_part/metric/hole_making.prt')
        if hashlib.sha256(template.read_bytes()).hexdigest()!='79c86085b3d20fdbb0949cfc672bbb832978602fa4c7b40ab04affd46c8d29e6':
            raise core.Unsupported('Unqualified standard boring template')
    if selected['template']=='xc_ms_base_v1':
        path=Path(__file__).resolve().parent/'Application/templates/xc_ms_base_v1.prt'
        if hashlib.sha256(path.read_bytes()).hexdigest()!='51031fd615542857f799d41f1dbc4be284083376a278538404b9a3784e63ffb7':
            raise core.Unsupported('Original base tool template changed')
        session=nx.Session.GetSession()
        for p in session.Parts:
            if p.FullPath and Path(p.FullPath).stem.lower()=='xc_ms_base_v1' and (Path(p.FullPath).resolve()!=path.resolve() or p.IsModified):
                raise core.Unsupported('Base template collision or unsaved changes')
        if selected['template'] not in session.CAMSession.GetTemplateTypes():session.CAMSession.AddTemplateType(str(path))
    g=setup.CAMGroupCollection;before={int(x.Tag) for x in g}
    if any(x.Name==name for x in g):raise core.Unsupported('Hole tool name collision')
    tool=g.CreateTool(setup.GetRoot(nx.CAM.CAMSetup.View.MachineTool),selected['template'],selected['subtype'],
        nx.CAM.NCGroupCollection.UseDefaultName.FalseValue,name)
    core._owned_new(tool,part,before);setup.SetTemplateStatus([tool],False,False)
    if selected['subtype']=='BORING_BAR_STD' and list(nx.UF.UFSession.GetUFSession().Cutter.AskTypeAndSubtype(tool.Tag))!=[2,15]:
        raise core.Unsupported('Standard boring template has wrong native cutter type')
    fields=fields_for(selected,number);factory=getattr(g,selected['builder'])
    with core._core._builder(factory(tool)) as b:
        if selected['family']=='thread_mill':
            import xc_threadmill_route
            xc_threadmill_route.tool_profile(b,selected,nx,core,configure=True,for_assembly=True)
        if selected['family']=='countersink':
            import xc_countersink_route
            xc_countersink_route.profile_check(b,core)
        for key,value in fields.items():core._core._value(b,key,value)
        core._core._commit(b)
    with core._core._builder(factory(tool)) as b:
        if selected['family']=='thread_mill':
            proof=xc_threadmill_route.tool_profile(b,selected,nx,core,for_assembly=True)
            uf=nx.UF.UFSession.GetUFSession()
            core._assert_equal(uf.Param.AskIntValue(tool.Tag,1187),proof['native_form'],'catalog thread mill form')
            core._assert_numbers([uf.Param.AskDoubleValue(tool.Tag,1185)],[proof['pitch_mm']],'catalog thread mill pitch')
        actual={key:float(getattr(b,key).Value) for key in fields}
        for key,value in fields.items():core._assert_numbers([actual[key]],[value],'hole tool '+key)
    if selected['family']=='tap':
        import xc_thread_persistence as persistence
        persistence.write(tool,persistence.TOOL_INTENT,dict(schema='xc.tap_tool/1.0',
            source_id=selected['id'],selected_id=selected['selected_id'],thread_intent=selected['thread_intent'],
            required_flute_mm=selected['explicit_override']['effective']['required_flute_mm']),nx)
    applied={'1B0','1B8','268','2B0','2B8','230'}
    if selected['family']=='thread_mill':applied.update(('2A8','2F0'))
    return tool,dict(name=name,tag=int(tool.Tag),source_id=selected['id'],source_name=selected['name'],
        parameters=actual,family=selected['family'],holder_verified=False,
        shank_policy='source shank diameter when positive; otherwise explicit straight shank equal cutter diameter',
        unapplied_source_fields={k:v for k,v in selected['fields'].items() if k not in applied})


def binding(op,tool,spec,nx,uf,core):
    actual=op.GetParent(nx.CAM.CAMSetup.View.MachineTool);s=spec['auto_tool'];d=s['dimensions_mm']
    core._assert_equal(int(actual.Tag),int(tool.Tag),'native cycle tool parent')
    values={str(k):float(uf.Param.AskDoubleValue(tool.Tag,k)) for k in (1000,1001,1002)}
    core._assert_numbers([values[str(k)] for k in (1000,1001,1002)],[d['D'],d['L'],d['FL']],'native cycle tool dimensions')
    factory=getattr(tool.OwningPart.CAMSetup.CAMGroupCollection,s['builder'])
    with core._core._builder(factory(tool)) as b:
        if s['family']=='thread_mill':
            import xc_threadmill_route
            xc_threadmill_route.tool_profile(b,s,nx,core)
            core._assert_equal(uf.Param.AskIntValue(tool.Tag,1187),5,'source thread mill form')
            core._assert_numbers([uf.Param.AskDoubleValue(tool.Tag,1185)],[s['fields']['2A8']['value']],'source thread mill pitch')
        fields=fields_for(s,b.TlNumberBuilder.Value)
        shape={key:float(getattr(b,key).Value) for key in fields}
        for key,value in fields.items():core._assert_numbers([shape[key]],[value],'cycle tool shape '+key)
    return dict(tool_tag=int(tool.Tag),tool_name=tool.Name,source_name=s['name'],source_id=s['id'],
        family=s['family'],parameters=values,shape=shape,verified=True)
