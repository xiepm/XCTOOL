"""Fresh NX geometry evidence for the independent extended feature graph."""
import math
import xc_feature_recognition as fr


def _distance(a,b):return math.sqrt(sum((x-y)**2 for x,y in zip(a,b)))


def _straight_spline(vertices,length,poles):
    """Certify a line from the entire unweighted control polygon, not a chord."""
    tol=1.e-7
    if len(vertices)!=2 or len(poles)<8 or len(poles)%4:return False
    if not all(math.isfinite(v) for v in [length,*vertices[0],*vertices[1],*poles]):return False
    if any(w!=1. for w in poles[3::4]):return False
    a,b=vertices
    span=math.dist(a,b)
    if span<=fr.TOL or abs(length-span)>tol:return False
    points=[poles[i:i+3] for i in range(0,len(poles),4)]
    if math.dist(points[0],b)<=tol:points.reverse()
    if math.dist(points[0],a)>tol or math.dist(points[-1],b)>tol:return False
    axis=[(v-u)/span for u,v in zip(a,b)]
    prev=-tol
    for p in points:
        t=sum((v-u)*d for u,v,d in zip(a,p,axis))
        if t<prev or t>span+tol or math.dist(p,[u+t*d for u,d in zip(a,axis)])>tol:return False
        prev=t
    return True


def _linear_edge(uf,edge,record):
    ev=uf.Eval.Initialize(edge.Tag)
    if not uf.Eval.IsSpline(ev):return False
    spline=uf.Eval.AskSpline(ev)
    if spline.IsPeriodic or spline.IsRational:return False
    count,poles=uf.Eval.AskSplineControlPts(ev)
    return (count==spline.NumControl and len(poles)==4*count and
            _straight_spline(record['vertices'],edge.GetLength(),poles))


def enrich(body,analysis):
    import NXOpen as nx
    import NXOpen.UF
    uf=nx.UF.UFSession.GetUFSession()
    if int(body.Tag)!=analysis['body_tag'] or int(body.OwningPart.Tag)!=analysis['part_tag']:
        raise ValueError('Native geometry owner changed')
    edges=fr.native_edges(body);native={int(e.Tag):e for e in body.GetEdges()}
    for e in edges:
        if not e['circular']:
            # Only enrich this analysis snapshot. Keep native kind, tag and topology.
            if not e['linear'] and len(e['vertices'])==2:
                try:e['linear']=_linear_edge(uf,native[e['tag']],e)
                except (nx.NXException,AttributeError,TypeError,ValueError,OverflowError):
                    e['linear']=False
            continue
        # Python returns a PointerWrapper and exposes no Eval.Free method.
        # Lifetime is binding-managed; no native ownership claim is inferred.
        evaluator=uf.Eval.Initialize(native[e['tag']].Tag)
        arc=uf.Eval.AskArc(evaluator);lo,hi=map(float,arc.Limits)
        x=list(arc.XAxis);y=list(arc.YAxis);center=list(arc.Center);r=float(arc.Radius)
        axis=[x[1]*y[2]-x[2]*y[1],x[2]*y[0]-x[0]*y[2],x[0]*y[1]-x[1]*y[0]]
        start=[center[i]+r*(math.cos(lo)*x[i]+math.sin(lo)*y[i]) for i in range(3)]
        end=[center[i]+r*(math.cos(hi)*x[i]+math.sin(hi)*y[i]) for i in range(3)]
        v0,v1=e['vertices'];sweep=hi-lo
        if _distance(v0,start)<1.e-4 and _distance(v1,end)<1.e-4:pass
        elif _distance(v0,end)<1.e-4 and _distance(v1,start)<1.e-4:sweep=-sweep
        else:
            e['arc_geometry_error']='Native evaluator endpoints disagree with edge vertices'
            continue
        e['arc_geometry']=dict(center=center,radius=r,axis=axis,sweep_radians=sweep,
            provenance='UF_EVAL_ask_arc radians + native edge vertices')
    faces={int(f.Tag):f for f in body.GetFaces()}
    for rec in analysis['faces']:
        f=faces[rec['tag']];rec['color']=int(f.Color);attrs={};unsupported=[]
        for attr in f.GetUserAttributes():
            if attr is None:continue
            mapping={nx.NXObject.AttributeType.String:'StringValue',nx.NXObject.AttributeType.Integer:'IntegerValue',
                     nx.NXObject.AttributeType.Real:'RealValue',nx.NXObject.AttributeType.Boolean:'BooleanValue'}
            field=mapping.get(attr.Type)
            if field is None or attr.Title in attrs:unsupported.append(str(attr.Title));continue
            value=getattr(attr,field)
            if isinstance(value,float) and not math.isfinite(value):unsupported.append(str(attr.Title));continue
            attrs[str(attr.Title)]=value
        rec['attributes']=attrs
        rec['attributes_complete']=not unsupported
        rec['attribute_readback']=dict(unsupported_or_duplicate_titles=unsupported,source='NXObject.GetUserAttributes')
        u0,u1,v0,v1=rec['uv_bounds'];samples=[];outside=0
        differential=[];differential_errors=[]
        for fu in (.2,.5,.8):
            for fv in (.2,.5,.8):
                uv=[u0+(u1-u0)*fu,v0+(v1-v0)*fv]
                # Python SDK exposes scalar u/v pointers: query exactly one UV.
                state=list(uf.Modeling.AskUvPointsContainment(1,uv[0],uv[1],f.Tag))
                if state not in ([1],[3]):outside+=1;continue
                props=uf.Modeling.AskFaceProps(f.Tag,uv)
                samples.append(dict(uv=uv,point=list(map(float,props[0])),normal=list(map(float,props[5])),
                    trimmed_membership_verified=True,containment=state[0]))
                if rec['uf_type'] in (20,23,43,65,66):
                    try:
                        value=uf.Modeling.EvaluateFace(f.Tag,nx.UF.UFConstants.UF_MODL_EVAL_DERIV2,uv)
                        fields={key:list(map(float,getattr(value,name))) for key,name in (
                            ('point','SrfPos'),('du','SrfDu'),('dv','SrfDv'),
                            ('duu','SrfD2u'),('duv','SrfDudv'),('dvv','SrfD2v'))}
                        if any(len(v)!=3 or not all(math.isfinite(x) for x in v) for v in fields.values()):
                            raise ValueError('Invalid native surface derivative vector')
                        if _distance(fields['point'],props[0])>1.e-7:
                            raise ValueError('Native evaluators disagree on the sample position')
                        differential.append(dict(fields,uv=uv,normal=list(map(float,props[5])),
                            part_tag=analysis['part_tag'],body_tag=analysis['body_tag'],face_tag=rec['tag'],
                            source='UF_MODL_evaluate_face:DERIV2',trimmed_membership_verified=True))
                    except Exception as exc:
                        differential_errors.append(dict(uv=uv,type=type(exc).__name__,message=str(exc)))
        rec['normal_samples']=samples
        rec['normal_sampling']=dict(grid='3x3 interior UV grid',outside_trim_count=outside,whole_face_extrema_proven=False)
        if rec['uf_type'] in (20,23,43,65,66):
            rec['differential_samples']=differential
            rec['differential_sampling']=dict(source='UF_MODL_evaluate_face:DERIV2',
                sample_count=len(differential),errors=differential_errors,
                whole_face_extrema_proven=False,continuity_proven=False)
    analysis['edges']=edges
    return analysis
