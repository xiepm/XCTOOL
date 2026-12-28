"""V6 108 using the original CavityMilling adaptive template in a batch copy."""
from WorkbenchCsvExterior import require
import WorkbenchCsvChamfer as ch

HASH='687941fe90fd8aee5a9e676d0e1661d4434a901f64ef0a15f3b262ae6572302f'
def inputs(a):
    f=a['parameter_source']
    require(a['csv_sha256']==HASH and a['line']==26 and a['process_type']=='108'
            and a['nx_builder']=='CavityMillingBuilder' and a['subtype']=='3D自适应开粗'
            and f['area_face_type']=='0' and f['stepover']=='0'
            and f['top_offset']==f['bottom_offset']=='0' and f['cut_feed']==f['spindle_rpm']=='-1',
            '未验证的外形动态铣参数')
    return dict(part_stock=float(f['side_stock']),side_stock=float(f['side_stock']),
                floor_stock=float(f['floor_stock']),level_step=float(f['depth_per_cut']))

def source_inputs(ev):
    a=ev['source']
    require('derived_from' not in ev and 'derived_from' not in a and ch.uid(a)==ev['tool'],
            '动态铣要求完整原表行和对应刀具，派生工序须另核')
    return inputs(a)

def read(b,op,nx):
    import complex_cam as cc,WorkbenchCsvFrame as frame
    uf=nx.UF.UFSession.GetUFSession()
    v=frame.snapshot(b,cc)
    for k in ('part','area','walls'):del v[k]
    v.update(ch.feeds(b,nx),mode=uf.Param.AskIntValue(op.Tag,270),
             stepover=b.BndStepover.PercentToolFlatBuilder.Value,
             raw_percent=uf.Param.AskDoubleValue(op.Tag,273),raw_floor=uf.Param.AskDoubleValue(op.Tag,264),
             raw_part=uf.Param.AskDoubleValue(op.Tag,265),step_limit=b.CutParameters.StepoverLimit.Value)
    return v

def validate(ev):
    q=ev['actual'];prev=ev['prior'];values=source_inputs(ev)
    require(values==ev['writes'],'动态铣原表刀具或参数不符')
    ch.confirm_feeds(ev)
    for k,v in values.items():
        require(abs(q[k]-v)<1.e-6,'动态铣回读不符 '+k)
    require(not q['same_stock'] and abs(q['raw_floor']-values['floor_stock'])<1.e-6 and
        abs(q['raw_part']-values['part_stock'])<1.e-6,'余量未生效')
    require(q['pattern']==prev['pattern']=='35' and q['level_type']==prev['level_type']=='1'
        and q['step_type']==prev['step_type']=='3' and q['mode']==prev['mode']==4
        and q['stepover']==q['raw_percent']==prev['stepover']==prev['raw_percent']==10.
        and q['step_limit']==prev['step_limit']==150.,'NX 动态开粗或步距模式发生变化')

def geometry(b,body,fixture):
    import complex_cam as cc
    require(all(list(cc._core._tags(g))==[obj.Tag]for g,obj in
        [(b.PartGeometry,body),(b.CutAreaGeometry,body),(b.CheckGeometry,fixture)]),'动态开粗零件、区域或夹具不符')

def configure(b,op,nx,ctx,ev,fixture,body):
    import complex_cam as cc,WorkbenchCsvMilling as mill
    p=ctx['part'];values=source_inputs(ev);cp=b.CutParameters
    require(nx.Session.GetSession().IsBatch and ctx['cfg']['stock_top']==0.,'只验证顶面无余量的试件')
    ev['prior']=read(b,op,nx)
    mill.inherit_registers(b)
    cc._core._geometry_binding(b,'PartGeometry',[body])
    cc._core._geometry(b,'CutAreaGeometry',[body],0.,.01)
    g=b.CheckGeometry;gs=g.CreateGeometrySet();gs.Selection.Add([fixture]);g.GeometryList.Append(gs)
    cp.FloorSameAsPartStock=False
    for k,attr in [('side_stock','WallStock'),('part_stock','PartStock'),('floor_stock','FloorStock')]:
        cc._core._length_value(cp,attr,values[k],nx.CAM)
        ev['writes'][k]=values[k]
    b.ToolAxisFix.ToolAxisType=nx.CAM.ToolAxisFixed.Types.Fixed
    b.ToolAxisFix.Vector=p.Directions.CreateDirection(nx.Point3d(0.,0.,0.),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
    top=p.Planes.CreatePlane(nx.Point3d(0.,0.,ctx['bounds'][5]),nx.Vector3d(0.,0.,1.),nx.SmartObject.UpdateOption.WithinModeling)
    b.CutLevel.RangeType=nx.CAM.CutLevel.RangeTypes.Automatic
    b.CutLevel.SetTopGeometry(top)
    # Literal zero is not a positive spacing. Keep the inherited percentage
    # and require the same readback after save. Preserve the input in source.
    cc._core._length_value(b.CutLevel.GlobalDepthPerCut,'DistanceBuilder',values['level_step'],nx.CAM,True)
    ev['writes']['level_step']=values['level_step']
    cc._core._commit(b)
