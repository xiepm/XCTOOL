#include "Panel.hpp"
#include "Dialogs.hpp"
#include <sstream>
#include <algorithm>

namespace xc {
void Panel::refreshToolLibrary() {
    if(!live_ || busy_) return;
    busy_=true;
    try {
        auto reply=live_(L"v4.library_status",provider_,L"");
        std::wistringstream input(reply);
        toolLibraryStatus_=L"当前刀库：未读取，请刷新结果";
        for(std::wstring s;std::getline(input,s);) {
            if(s.rfind(L"@tool_library\t",0)==0) toolLibraryStatus_=s.substr(14);
            if(s.rfind(L"@provider\t",0)==0) provider_=s.substr(10);
        }
    } catch(...) {toolLibraryStatus_=L"当前刀库：读取失败，请刷新结果";}
    busy_=false;
    for(auto h:providers_) if(h) InvalidateRect(h,nullptr,FALSE);
}

void Panel::liveCommand(const std::wstring& action) {
    if (!live_ || busy_) return;
    const int page = workflow_.stage;
    std::wstring command=action;
    std::wstring token;
    if(selected_>=0 && selected_<static_cast<int>(liveRows_.size())) token=liveRows_[selected_].label;
    if(action==L"v4.origin" || action==L"v4.clearance" || action==L"v4.requirements" || action==L"v4.resources" || action==L"v4.holder" || action==L"v4.thread") {
        busy_=true;
        auto inputText=live_(action+L".read",provider_,(action==L"v4.holder" || action==L"v4.thread")?token:L"");
        busy_=false;
        std::wistringstream input(inputText);
        std::vector<Field> draft;
        for(std::wstring s;std::getline(input,s);) {
            auto pos=s.find(L'\t');
            if(pos==std::wstring::npos || pos==0) {show(s);MessageBoxW(window_,s.c_str(),L"XCtool · 请先处理",MB_OK|MB_ICONINFORMATION);return;}
            if(s.substr(0,pos)!=L"@provider") draft.push_back({s.substr(0,pos),s.substr(pos+1)});
        }
        if(draft.empty()) {show(L"未读取到草稿字段");return;}
        if(!EditFields(instance_,window_,action==L"v4.holder"?L"刀柄装配 · 确定后写入同源刀具并重算":action==L"v4.thread"?L"螺纹孔与底孔参数 · 下一组填写全部字段":L"修改草稿 · 确定后应用",draft)) {show(L"已取消，未应用草稿");return;}
        token.clear();
        for(const auto& f:draft) {
            if(f.value.find_first_of(L"\r\n\t")!=std::wstring::npos) {show(L"字段中不能包含换行或制表符");return;}
            if(!token.empty()) token+=L"\t";
            token+=f.value;
        }
        // Preserve leading empty fields by joining by index.
        token.clear();
        for(size_t i=0;i<draft.size();++i) {if(i) token+=L"\t";token+=draft[i].value;}
        command=action+L".apply";
    }
    if(action==L"v4.mcs_apply" && (resultKind_!=L"v4.mcs_list" || token.empty())) {
        show(L"请先在列表中选中一套绝对 +Z 的加工基准。");return;
    }
    if(action==L"v4.library_apply") {
        if(resultKind_!=L"v4.library_list" || token.empty()) {
            show(L"请先在刀库列表中选中一项，再点“确认使用”。");return;
        }
    }
    if(action==L"v4.method_apply" && (resultKind_!=L"v4.methods" || token.empty())) {show(L"请先选中一个外形、框或孔模板。");return;}
    if(action==L"v4.package") {
        token.clear();
        for(int i=0;i<6 && i<static_cast<int>(workflow_.artifacts.size());++i)
            if(workflow_.artifacts[i].selected) token+=std::to_wstring(i)+L",";
    }
    if (action == L"v4.up" || action == L"v4.down") {
        if (resultKind_ != L"v4.operations" || selected_ < 0 || selected_ >= static_cast<int>(liveRows_.size()) ||
            liveRows_[selected_].label.empty()) {
            show(L"先读取工序，选择要移动的工序。"); return;
        }
        token = liveRows_[selected_].label;
        if (!confirm(std::wstring(action==L"v4.up"?L"上移":L"下移") + L"当前 NX 程序中的工序？\n\n" +
                liveRows_[selected_].value + L"\n\n仅与同组相邻工序交换。变更后须重新核查加工顺序和刀路，不会自动保存。")) return;
    }
    if (action==L"post" || action==L"v4.post") {
        if((resultKind_!=L"posts" && resultKind_!=L"v4.posts") || selected_<0 || selected_>=static_cast<int>(liveRows_.size()) ||
            liveRows_[selected_].label.empty()) {show(L"请先选择一个可用后处理器。");return;}
        token=liveRows_[selected_].label;

    }
    if(action==L"v4.apply_numbers" && !confirm(L"应用列表中的刀号分配并重算受影响工序？\n只更新本工程的 T/H/D，不改原刀库；实机刀位需另行核对。")) return;
    if (action==L"v4.existing" && !confirm(L"将当前工程的全部工序作为本批？\n按当前来源的刀库校验全部工序。会替换本次工作台记录，不改动 NX 工序。")) return;
    if (action==L"v4.begin" && !confirm(L"记录当前工序作为起点？\n会替换本部件上次记录，后续只处理此后新增的工序。")) return;
    if (action==L"v4.generate" && !confirm(L"在当前 NX 部件中重算本批工序的刀路？\n请先核查工序名单、刀具、装夹、毛坯和坐标。不会自动保存。")) return;
    busy_ = true;
    show(L"正在调用 NX，请稍候…");
    UpdateWindow(footerStatus_);
    std::wstring reply;
    try { reply = live_(command,action.rfind(L"v4.",0)==0?provider_:library_,token); }
    catch (...) { reply = L"\t未完成 · NX 接口异常，请查看日志。"; }
    busy_ = false;
    const auto prior = context_.tag;
    refreshContext();
    if (prior != context_.tag || workflow_.stage != page) {
        if (action != L"v4.example") return;
        // OpenBaseDisplay can switch the work part before NX reports a
        // partial load. Do not replace the failure with an operations refresh.
        if (!reply.empty() && reply.rfind(L"\t未完成", 0) != 0) {
            livePage(2);
            return;
        }
        workflow_.stage = 0;
    }
    liveRows_.clear(); selected_ = -1;
    resultKind_ = (action==L"v4.up" || action==L"v4.down") ? L"v4.operations" : action;
    std::wistringstream input(reply);
    for (std::wstring s; std::getline(input,s);) {
        auto pos = s.find(L'\t');
        if (pos != std::wstring::npos && s.substr(0,pos)==L"@provider") {provider_=s.substr(pos+1);continue;}
        if (pos != std::wstring::npos && s.substr(0,pos)==L"@tool_library") {toolLibraryStatus_=s.substr(pos+1);continue;}
        if (pos == std::wstring::npos) liveRows_.push_back({L"",s});
        else liveRows_.push_back({s.substr(0,pos),s.substr(pos+1)});
    }
    if (liveRows_.empty()) liveRows_.push_back({L"",L"未收到联动结果。"});
    AppendLog(L"联动 " + action + L" · " + liveRows_[0].value + L" · 行数 " + std::to_wstring(liveRows_.size()));
    show(liveRows_[0].value);
    rebuild(true);
}
void Panel::livePage(int index) {
    if (index<0 || index>4 || busy_) return;
    workflow_.stage=index;
    liveRows_.clear(); resultKind_.clear(); selected_=-1; banner_.clear();
    rebuild(true);
    if (index==0) liveCommand(L"v4.refresh");
    if (index==1) liveCommand(L"v4.refresh");
    if (index==2) liveCommand(L"v4.operations");
    if (index==3) liveCommand(L"v4.posts");
    if (index==4) liveCommand(L"v4.receipt");
}
void Panel::changeProvider(int index) {
    if(busy_) return;
    auto before=provider_;
    provider_=index==0?L"MOSHENG":L"XCTOOL";
    liveCommand(L"v4.provider");
    // Python returns the persisted source if switching is blocked by an outstanding command.
    for(auto h:providers_) InvalidateRect(h,nullptr,FALSE);
}
void Panel::buildLive() {
    const int stage=workflow_.stage;
    auto call=[this](const wchar_t* id) { return [this,id]{liveCommand(id);}; };
    const wchar_t* hints[]{
        L"选择零件，再确认毛坯、加工基准和设备。",
        L"找出要加工的位置，再确认加工方法。",
        L"先处理问题，再调整工序和常用参数。",
        L"看加工过程、检查问题，再生成并核对 NC。",
        L"勾选所需资料，检查完整性后统一打包。"};
    line(toolLibraryStatus_,Style::Label,42);
    line(hints[stage],Style::Muted,35);
    if(stage==0) {
        actions({{L"打开教学示例",call(L"v4.example")},{L"图文操作说明",call(L"v4.help")}});
        if(provider_==L"XCTOOL") {
            actions({{L"选择零件",call(L"v4.select_part")},{L"优化面",call(L"v4.optimize_faces")}});
            actions({{L"XCTOOL 自动编程",call(L"v4.create")},{L"切换加工基准",call(L"v4.mcs_list")}});
            actions({{L"设置毛坯（NX）",call(L"v4.stock")},{L"原生 MCS",call(L"v4.native_origin")}});
        } else actions({{L"选择零件",call(L"v4.select_part")},{L"设置毛坯（NX）",call(L"v4.stock")}});
        actions({{L"设置加工零点",call(L"v4.origin_pick")},{L"设置安全平面",call(L"v4.clearance_pick")}});
        actions({{L"记录机床和夹具",call(L"v4.resources")},{L"选择刀具库",[this]{liveCommand(L"v4.library_list");}}});
    } else if(stage==1) {
        if(provider_==L"XCTOOL") actions({{L"材料和加工要求",call(L"v4.requirements")},{L"夹具和装夹条件",call(L"v4.resources")}});
        if(provider_==L"XCTOOL") actions({{L"优化面",call(L"v4.optimize_faces")},{L"选择刀具库",[this]{liveCommand(L"v4.library_list");}}});
        else actions({{L"选择刀具库",[this]{liveCommand(L"v4.library_list");}}});
        actions({{L"打开特征几何",call(L"v4.recognize")},{L"打开工序模板",call(L"v4.methods")}});
        actions({{provider_==L"MOSHENG"?L"模圣自动编程":L"XCTOOL 自动编程",call(L"v4.create")},{L"接入已存工程",call(L"v4.existing")}});
        if(provider_==L"XCTOOL") actions({{L"设置螺纹孔",call(L"v4.thread_pick")},{L"查看螺纹设置",call(L"v4.thread_list")}});
        if(provider_==L"XCTOOL") actions({{L"切换加工基准",call(L"v4.mcs_list")},{L"查看本批检查报告",call(L"v4.current_report")}});
        if(provider_==L"XCTOOL") actions({{L"显示本批刀路",call(L"v4.show_current")},{L"定位残料面",call(L"v4.stock_faces")}});
        if(provider_==L"XCTOOL") actions({{L"手动设置编程参数",call(L"v4.manual_create")}});
        line(provider_==L"MOSHENG"?L"核对吸盘组合、对应 V9 刀库、工件与 MCS。":L"首次自动准备毛坯和零点，核对工序后生成到当前工程。",Style::Muted,38);
    } else if(stage==2) {
        if(provider_==L"XCTOOL") actions({{L"复核工序参数",call(L"v4.audit_parameters")},{L"工序模板参数表",call(L"v4.parameter_catalog")}});
        actions({{L"查看问题",call(L"v4.issues")},{L"修改工序",call(L"v4.edit")}});
        actions({{L"更新刀路",call(L"v4.generate")}});
        if(provider_==L"XCTOOL") actions({{L"刀柄装配",call(L"v4.holder_tools")}});
    } else if(stage==3) {
        if(provider_==L"XCTOOL") actions({{L"选择要回放的工序",call(L"v4.operations")}});
        actions({{L"播放加工过程",call(L"v4.replay")},{L"检查加工问题",call(L"v4.check")}});
        if(provider_==L"XCTOOL") actions({{L"运行材料去除",call(L"v4.material")},{L"恢复几何显示",call(L"v4.material_restore")}});
        actions({{L"生成NC程序",call(L"v4.post")},{L"选择现成后处理",call(L"v4.posts")}});
        line(L"刀路、NC 静态检查与机床仿真分别记录。",Style::Muted,35);
    } else {
        const wchar_t* names[]{L"NC 程序",L"装夹图",L"刀具清单",L"工序卡",L"作业指导书",L"仿真报告"};
        for(int i=0;i<6;++i) {
            bool selected=i<static_cast<int>(workflow_.artifacts.size()) && workflow_.artifacts[i].selected;
            add(std::wstring(selected?L"☑  ":L"☐  ")+names[i],selected?Style::Checked:Style::Check,12,y_,width_-42,27,[this,i] {
                if(i<static_cast<int>(workflow_.artifacts.size())) workflow_.artifacts[i].selected=!workflow_.artifacts[i].selected;
                rebuild();
            }); y_+=30;
        }
        actions({{L"生成资料包",call(L"v4.package")}});
        actions({{L"预览资料",call(L"v4.preview")},{L"打开目录",call(L"v4.folder")}});
    }
    actions({{more_?L"收起更多设置":L"更多设置",[this]{more_=!more_;rebuild();}}});
    if(more_) {
        if(stage==0) {
            actions({{L"数值设置 MCS",call(L"v4.origin")},{L"数值设置安全高度",call(L"v4.clearance")}});
            actions({{L"确认加工要求",call(L"v4.requirements")},{L"读取准备状态",call(L"v4.refresh")}});
            if(provider_==L"MOSHENG") {
            actions({{L"吸盘组合与 V9",call(L"vacuum")},{L"模圣模板库",call(L"catalog")}});
            actions({{L"默认策略检查",call(L"ms_check")},{L"选择刀库 / 外形",call(L"libraries")}});
            actions({{L"模圣刀具清单",call(L"ms_tools")},{L"XC 刀具清单",call(L"tools")}});
            actions({{L"恢复模圣配置",[this]{library_.clear();liveCommand(L"prepare");}}});
            } else actions({{L"选择工艺模板",call(L"v4.methods")},{L"当前刀库清单",call(L"v4.tools")}});
        } else if(stage==1) {
            if(provider_==L"XCTOOL") actions({{L"源模板自动编程（外形/框/孔）",call(L"v4.source_create")}});
            if(provider_==L"MOSHENG") actions({{L"读取原生螺纹",call(L"v4.threads")},{L"标记选中曲面",call(L"v4.surfaces")}});
            actions({{L"记录编程前状态",call(L"v4.begin")},{L"读取新增工序",call(L"v4.batch")}});
            actions({{L"图文操作说明",call(L"v4.help")}});
            if(provider_==L"MOSHENG") {
            actions({{L"用模圣配置匹配",call(L"match")},{L"比较模圣刀库",call(L"compare")}});
            actions({{L"XC 特征识别",call(L"recognize")},{L"XC 模板助手",call(L"templates")}});
            actions({{L"XC 兼容预览",call(L"xc_preview")},{L"用 XC 配置匹配",call(L"xc_match")}});
            actions({{L"模圣配置 → XC 编程",call(L"ms_auto")},{L"XC 原版编程",call(L"auto")}});
            }
        } else if(stage==2) {
            actions({{L"预览刀号分配",call(L"v4.plan_numbers")},{L"应用刀号分配",call(L"v4.apply_numbers")}});
            actions({{L"刀号管理",call(L"v4.numbers")},{L"刀具核对",call(L"v4.issues")}});
            actions({{L"读取 NX 工序",call(L"v4.operations")},{L"读取新增工序",call(L"v4.batch")}});
            actions({{L"上移工序",call(L"v4.up")},{L"下移工序",call(L"v4.down")}});
            actions({{L"XC 刀路检查",call(L"verify")}});
        } else if(stage==3) {
            actions({{L"原生后处理窗口",call(L"v4.native_post")},{L"读取本批回执",call(L"v4.receipt")}});
        } else {
            actions({{L"查看本批回执",call(L"v4.receipt")},{L"导出本批 CLSF",call(L"v4.clsf")}});
        }
    }
    if (!liveRows_.empty()) {
        section(resultKind_==L"v4.mcs_list"?L"选择加工基准 · 原点坐标（mm）":resultKind_==L"v4.library_list"?L"选择刀库 · 选中后点确认使用":resultKind_==L"libraries"?L"选择刀库或组合 · 仅当前部件":resultKind_==L"compare"?L"点击刀库重新匹配 · 保留当前外形":L"联动结果");
        std::vector<std::wstring> rows;
        for (const auto& item:liveRows_) rows.push_back(item.value);
        if(resultKind_==L"v4.library_list")
            actions({{L"确认使用",call(L"v4.library_apply")},{L"查看刀具",call(L"v4.tools")}});
        if(resultKind_==L"v4.mcs_list")
            actions({{L"确认使用此基准",call(L"v4.mcs_apply")}});
        list(rows,selected_,std::clamp(static_cast<int>(rows.size()),2,11),[this](int i){
            selected_=i;
            if ((resultKind_==L"libraries" || resultKind_==L"compare") && !liveRows_[i].label.empty()) {
                library_=liveRows_[i].label; liveCommand(resultKind_==L"compare"?L"match":L"prepare");
            } else {
                show(liveRows_[i].value);
                if(!liveRows_[i].label.empty() && (resultKind_==L"v4.operations" || resultKind_==L"recognize" || resultKind_==L"v4.recognize")) {
                    try {live_(L"v4.highlight",provider_,liveRows_[i].label);} catch(...) {}
                }
            }
        });
        if(resultKind_==L"v4.library_list") {
            line(provider_==L"MOSHENG"?L"确认后用于本工程自动编程，并同步模圣当前刀库。管理刀库只编辑内容，关闭后请重新选择并确认。":L"确认后绑定 XCTOOL 自动编程。支持原字节 V6/V9；“本机”和“XC 参考”是不同来源。",Style::Muted,42);
        }
        if(resultKind_==L"v4.methods" && provider_==L"XCTOOL")
            actions({{L"确认使用此模板",call(L"v4.method_apply")}});
        if(resultKind_==L"v4.numbers" && provider_==L"XCTOOL")
            actions({{L"应用刀号分配",call(L"v4.apply_numbers")}});
        if(resultKind_==L"v4.thread_pick" || resultKind_==L"v4.thread_edit")
            actions({{L"填写参数并确认",call(L"v4.thread")}});
        if(resultKind_==L"v4.thread_list")
            actions({{L"编辑所选孔",call(L"v4.thread_edit")},{L"移除所选绑定",call(L"v4.thread_remove")}});
        if(resultKind_==L"v4.holder_tools")
            actions({{L"为所选刀具选择刀柄",call(L"v4.holder_catalog")}});
        if(resultKind_==L"v4.holder_catalog")
            actions({{L"设置装配并确认使用",call(L"v4.holder")}});
        if(resultKind_==L"v4.tools")
            actions({{L"返回选择并确认使用",call(L"v4.library_list")}});
        actions({{L"查看所选行详情",[this]{
            if (selected_<0) {show(L"请在列表中选择一条记录。"); return;}
            MessageBoxW(window_,liveRows_[selected_].value.c_str(),L"XCtool · 联动详情",MB_OK);
        }}});
    } else line(L"点击上方命令读取真实数据。",Style::Muted);
    line(L"原生窗口确定或取消后自动回读，可直接继续。刷新结果用于再次核对。",Style::Muted,33);
}
}
