"""Exercise both NX live tuple inputs and sealed JSON list inputs."""
import hashlib
import json
import pytest

import WorkbenchEntryAudit as entry
import WorkbenchIndexedEntry as indexed
import WorkbenchP4 as p4


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("fault", ["ok","replay","axis","guard","hash","source","stock","mesh",
                                   "tag","scan","part","plate","wrong_part","open","no_flute"])
def test_crosscheck_previous_cut_in_memory_and_after_reload(tmp_path,fault):
    def save(path,doc):
        path.write_text(json.dumps(doc),encoding="utf8")

    root=tmp_path/"original"
    root.mkdir()
    axes=[0,0,1] if fault=="replay" else (0,0,1)
    old=dict(name="SRC_FRONT",axis=axes,guard_tag=10,retained=True,length=22.,
             gouge=dict(tag=38,native_status="Checked",completed=True,gouges=0,holder_collisions=0,
                        diagnostics=dict(execution_observed=True,codes=[]),check_scope=dict(holder_requested=True)))
    step=dict(name="FINISH_FRONT",axis=axes,guard_tag=10)
    if fault=="axis":step["axis"]=(1,0,0)
    if fault=="guard":step["guard_tag"]=11
    raw=b"TOOL PATH/SRC_FRONT,TOOL,A\nEND-OF-PATH\n"
    after=raw+b"TOOL PATH/FINISH_FRONT,TOOL,B\nEND-OF-PATH\n"
    (tmp_path/"original.cls").write_bytes(raw)
    (tmp_path/"cleanup.cls").write_bytes(after if fault!="source" else b"other")
    x=1. if fault=="stock" else 6.
    v=[[x,0.,0.],[x+1.,0.,0.],[x,1.,0.],[x,0.,1.]]
    triangles=[[v[i] for i in face] for face in ((0,2,1),(0,1,3),(1,2,3),(2,0,3))]
    blob=json.dumps(dict(units="mm",source="NX_native_toolpath_IPW",triangles=triangles),
                    separators=(",",":")).encode()
    (root/"final_ipw.json").write_bytes(blob if fault!="mesh" else blob+b"\n")
    mesh=dict(file_sha256=digest(blob),triangles=4)
    status="MESH_GENERATED"
    scan=dict(mesh_sha256=digest(blob),triangles=4,sample_count=17,offset_mm=.18,
              boundary_or_nonmanifold_edges=int(fault=="open"),missing=int(fault=="part"))
    save(root/"comparison.json",scan)
    save(root/"fine.json",dict(scan,offset_mm=.18 if fault=="scan" else .06))
    save(tmp_path/"plan.json",dict(analysis=dict(part_tag=21)))
    save(root/"material.json",dict(mesh=mesh,status=status,part_tag=22 if fault=="wrong_part" else 21,
        checkpoint_removed=True,profile=dict(ipw=dict(chordal_tolerance_mm=.0008)),
        operations=[dict(name=old["name"],tag=92 if fault=="tag" else 38,status="GENERATED")]))
    motion=dict(unresolved=[],operations=dict(SRC_FRONT=dict(clear=True,plate_clearance_mm=6.)))
    stage=dict(status=status,operations=1,clsf_sha256=digest(raw),motion=motion,mesh=mesh,residual=scan)
    state=dict(original_operations=["SRC_FRONT"],original=stage,auxiliary=[old],
               fixture=dict(gap_mm=.1 if fault=="plate" else 6.))
    prior=[(-21.,indexed.distance((-6.,0.),(6.,0.)),4.)] if fault!="no_flute" else []
    def run():
        return entry._through_gap(tmp_path,state,step,(0.,0.,21.,1.,0.,0.,0.,1.,0.),(0.,0.,-21.),
                                  3.,(-50.,-25.,0.,50.,25.,21.),prior,digest(after) if fault!="hash" else "bad")
    if fault in ("ok","replay"):
        assert run()==3.
    elif fault in ("no_flute","stock"):
        assert run() is None
    else:
        with pytest.raises(ValueError):
            run()


def test_engraving_engage_height_has_a_clearance_reserve():
    row=dict(micro_trial=True,axis=(0,0,1),face_tags=[38])
    face=dict(uf_type=22,bounds=[0.,0.,19.799999999999,1.,1.,19.8])
    ctx=dict(info={38:face},bounds=[0.,0.,0.,10.,20.,20.])
    assert p4._entry_height(ctx,row,.2)==.36
    face["bounds"][2]=face["bounds"][5]=19.77
    assert p4._entry_height(ctx,row,.1)==.39
    row["axis"]=(0,1,0)
    assert p4._entry_height(ctx,row,.1)==.4
    assert p4._entry_height(ctx,{},2.)==.26


def test_micro_comparison_is_reproducible_with_all_original_warnings(monkeypatch,tmp_path):
    import WorkbenchProcess as process
    import WorkbenchPreflightComparison as comparison
    proof=dict(request=dict(rpm=3000,feed=600.,stepdown=.08),reference=dict(code="catalog"),
               hypothetical=True,reference_material="S50C",reference_mode="SLOTTING",
               reference_ratio=.06,input_errors=["original overload"])
    rec=dict(name="REST_MARK",tool_id="catalog",rpm=3000.,feed=2.4,stepdown=.01)
    pre=dict(items=[dict(record=rec,conditional=False,micro_trial=proof,assessment=dict(review=[],errors=[]))])
    row=dict(id="REST_MARK",label="Engrave（浅槽）",record=rec,assessment=dict(review=["fixture"],errors=[]))
    audit=dict(operations=[row])
    monkeypatch.setattr(process,"_verified_schedule",lambda *_:(pre,"1"*64))
    info={}
    process.compare_schedule(tmp_path,{},audit,info)
    raw=(tmp_path/"preflight_comparison.json").read_bytes()
    assert info['comparison_sha256']==digest(raw)
    assert json.loads(raw)==comparison.compare(pre,json.loads(json.dumps(audit)))
    warnings=json.loads(raw)["items"][0]["new_review"]
    assert "原请求 · original overload" in warnings and "fixture" in warnings
    assert "S3000 F600" in warnings[0] and "F2.4" in warnings[0]
