#include "Panel.hpp"
#include "Dialogs.hpp"
#include <algorithm>
#include <shellapi.h>

namespace xc {
namespace {
std::wstring Mark(bool done) { return done ? L"☑  " : L"☐  "; }
std::wstring Truncate(const std::wstring& text, size_t length) {
    return text.size() <= length ? text : text.substr(0,length-1) + L"…";
}
bool HasText(const std::wstring& text) { return text.find_first_not_of(L" \t\r\n") != std::wstring::npos; }
}
void Panel::editGroup(int i) {
    auto& group = workflow_.preparation[i];
    const auto prior = DescribeFields(group.fields);
    if (EditFields(instance_, window_, group.title + L" · 演示配置", group.fields)
        && prior != DescribeFields(group.fields)) {
        workflow_.changed(0, L"修改演示配置 · " + group.title);
        show(L"已更新草稿，下游阶段需要复核。");
        rebuild();
    }
}

void Panel::buildPrepare() {
    line(L"登记输入、确认基准和加工资源。", Style::Muted);
    const wchar_t* edits[]{L"编辑输入信息",L"编辑加工任务",L"设置基准 / MCS / WCS",
                           L"设置安全平面",L"选择毛坯 / 修改余量",L"选择机床 / 刀具库 / 夹具库"};
    for (int i = 0; i < static_cast<int>(workflow_.preparation.size()); ++i) {
        const auto& group = workflow_.preparation[i];
        section(group.title);
        if (i == 0) {
            line(context_.connected ? L"当前部件（只读） " + (context_.part.empty() ? L"无" : context_.part)
                                    : L"当前部件 · NX 未连接", Style::Muted);
            for (const auto& field : group.fields) line(field.label + L"  " + Truncate(field.value,42));
            const auto browse = [this](int field, const wchar_t* filter) {
                auto file = SelectFile(window_,filter);
                if (file.empty()) return;
                workflow_.preparation[0].fields[field].value = std::move(file);
                workflow_.changed(0, L"登记本地附件路径（演示）");
                show(L"已登记路径。打开模型 / 解析图纸待接入。");
                rebuild();
            };
            actions({{L"选择模型", [browse]{browse(0,L"NX 或 STEP 零件\0*.prt;*.stp;*.step\0\0");}},
                     {L"选择图纸", [browse]{browse(1,L"工程图纸\0*.pdf;*.dwg;*.dxf\0\0");}},
                     {L"辅助资料", [browse]{browse(2,L"全部文件\0*.*\0\0");}}});
        } else {
            for (size_t n = 0; n < group.fields.size(); n += 2) {
                const auto& f = group.fields[n];
                auto text = f.label + L" " + f.value;
                if (n+1 < group.fields.size()) text += L"    " + group.fields[n+1].label + L" " + group.fields[n+1].value;
                line(text);
            }
        }
        if (i == 3) line(L"实际安全高度需结合夹具与机床验证。", Style::Muted);
        actions({{edits[i],[this,i]{editGroup(i);}}});
        if (i == 1) actions({{L"载入演示加工要求", [this]{
            workflow_.fillDemoRequirements();
            show(L"已填入演示要求，等待逐项人工确认。");
            rebuild();
        }}});
        if (i == 4) actions({{L"从包容体设置（演示）",[this]{
            auto& fields = workflow_.preparation[4].fields;
            fields[0].value=L"自动包容块"; fields[1].value=L"150 × 100 × 40";
            workflow_.changed(0, L"按演示包容体重新设置毛坯");
            rebuild();
        }}});
    }
}
void Panel::buildFeatures() {
    line(L"演示识别结果 · 高亮到 NX 视图区待接入。", Style::Muted);
    section(L"特征分类");
    std::vector<std::wstring> labels;
    for (const auto& f : workflow_.features)
        labels.push_back(f.id + L"  " + f.category + L" ×" + std::to_wstring(f.count) +
                         (f.reviewed ? L"   已审核" : f.templateName.empty() ? L"   待人工处理" : L"   待确认"));
    list(labels, feature_, 5, [this](int i){ feature_=i; rebuild(); });
    const auto& f = workflow_.features.at(static_cast<size_t>(feature_));
    section(L"选中特征 · " + f.id);
    line(L"关键尺寸  " + f.dimensions);
    line(L"方向 / 装夹  " + f.setup);
    line(L"识别来源  " + f.source);
    line(std::wstring(L"识别状态  ") + (f.reviewed ? L"已人工审核（演示）" :
         f.templateName.empty() ? L"识别或匹配待处理" : L"待确认"));
    line(L"要求关联  " + (f.missing.empty() ? L"已提供演示依据" : f.missing));
    section(L"工艺匹配");
    line(L"模板  " + (f.templateName.empty() ? L"待匹配" : f.templateName));
    line(L"工序链  " + (f.chain.empty() ? L"待填写" : f.chain));
    line(L"刀具建议  " + (f.tool.empty() ? L"待确认" : f.tool));
    line(L"依据  " + f.basis);
    actions({{L"修改匹配 / 人工处理", [this]{
        auto& f = workflow_.features.at(static_cast<size_t>(feature_));
        std::vector<Field> data{{L"模板 / 人工处理",f.templateName},{L"工序链",f.chain},{L"刀具建议",f.tool},
                                {L"识别来源",f.source},{L"匹配依据",f.basis},{L"缺失信息",f.missing}};
        if (!EditFields(instance_,window_,L"特征匹配 · " + f.id,data)) return;
        f.templateName=data[0].value; f.chain=data[1].value; f.tool=data[2].value;
        f.source=data[3].value; f.basis=data[4].value; f.missing=data[5].value; f.reviewed=false;
        workflow_.changed(1,L"已修改特征匹配 · "+f.id); rebuild();
    }},{L"确认该特征", [this]{
        auto& f = workflow_.features.at(static_cast<size_t>(feature_));
        if ((!f.missing.empty() || f.templateName.empty())) {
            std::vector<Field> fields{{L"处理 / 豁免依据", L""}};
            if (!EditFields(instance_,window_,L"处理待确认特征 · "+f.id,fields) || !HasText(fields[0].value)) return;
            f.basis = fields[0].value;
            if (f.templateName.empty()) f.templateName = L"人工处理（演示）";
            f.missing.clear();
        }
        f.reviewed = true;
        workflow_.changed(1,L"人工审核特征 · "+f.id); rebuild();
    }}});
    section(L"未识别 / 未匹配 / 缺失要求");
    std::wstring unresolved;
    for (const auto& item : workflow_.features) if (item.templateName.empty() || !item.missing.empty())
        unresolved += (unresolved.empty() ? L"" : L"、") + item.id;
    line(unresolved.empty() ? L"无待处理条目" : unresolved, unresolved.empty() ? Style::Muted : Style::Danger);
}
void Panel::editOperation() {
    auto& op = workflow_.operations.at(static_cast<size_t>(operation_));
    auto fields = op.fields;
    fields.push_back({L"装夹组", op.setup});
    fields.push_back({L"修改原因", L""});
    if (!EditFields(instance_,window_,L"修改工序 · " + op.id,fields)) return;
    const auto reason = fields.back().value;
    fields.pop_back();
    const auto setup = fields.back().value;
    fields.pop_back();
    if (!HasText(reason) || !HasText(setup)) { show(L"请填写装夹组和修改原因。"); return; }
    const auto before = op.setup + L" · " + DescribeFields(op.fields);
    const auto after = setup + L" · " + DescribeFields(fields);
    if (before == after) return;
    auto check = op;
    check.fields = fields;
    if (!ValidOperations({check})) { show(L"参数需要有限的有效数值，且工序名称和刀具非空。"); return; }
    op.fields = std::move(fields); op.setup = setup; op.dirty = true;
    workflow_.record(op.id,before,after,reason);
    rebuild();
}
void Panel::moveOperation(int direction) {
    const auto from = operation_;
    const auto to = from + direction;
    if (to < 0 || to >= static_cast<int>(workflow_.operations.size())) { show(L"已到序列边界。"); return; }
    auto& ops = workflow_.operations;
    if (ops[from].setup != ops[to].setup) { show(L"跨装夹移动请先修改装夹组。"); return; }
    const auto id = ops[from].id;
    std::swap(ops[from],ops[to]);
    ops[from].dirty = ops[to].dirty = true;
    operation_ = to;
    workflow_.record(id,std::to_wstring(from+1),std::to_wstring(to+1),L"人工调整同一装夹内的加工顺序");
    rebuild();
}
void Panel::buildOperations() {
    auto& ops = workflow_.operations;
    section(L"装夹 / 工序队列");
    std::vector<std::wstring> rows;
    for (const auto& op : ops)
        rows.push_back(op.setup + L"  /  " + op.id + L"  " + op.fields[0].value +
                       (op.dirty ? L"  待重算" : L""));
    if (ops.empty()) line(L"队列为空，请添加演示工序。",Style::Muted);
    else {
        operation_ = std::clamp(operation_, 0, static_cast<int>(ops.size())-1);
        list(rows,operation_,std::min(5,static_cast<int>(rows.size())),[this](int i){operation_=i;rebuild();});
    }
    actions({{L"上移", [this]{if (!workflow_.operations.empty()) moveOperation(-1);}},
             {L"下移", [this]{if (!workflow_.operations.empty()) moveOperation(1);}},
             {L"添加", [this]{
                 auto& ops = workflow_.operations;
                 if (ops.size() >= 250) { show(L"演示草稿最多支持 250 道工序。"); return; }
                 unsigned serial = 10;
                 while (std::any_of(ops.begin(),ops.end(),[serial](const auto& op){return op.id == L"OP-" + std::to_wstring(serial);})) serial += 10;
                 auto op=DemoOperation(serial);
                 const auto id=op.id;
                 ops.push_back(std::move(op)); operation_=static_cast<int>(ops.size())-1;
                 workflow_.record(id,L"无",L"新增演示工序",L"人工添加工序"); rebuild();
             }},{L"删除", [this]{
                 auto& ops=workflow_.operations;
                 if (ops.empty() || !confirm(L"删除选中的演示工序？")) return;
                 const auto old=ops.at(static_cast<size_t>(operation_));
                 ops.erase(ops.begin()+operation_);
                 for (auto& op : ops) op.dirty = true;
                 workflow_.record(old.id,DescribeFields(old.fields),L"已删除",L"人工确认删除工序"); rebuild();
             }}});
    if (!ops.empty()) {
        const auto& op=ops.at(static_cast<size_t>(operation_));
        section(L"工序属性 · " + op.id);
        line(L"当前工序  " + op.fields[0].value + L"  /  " + op.fields[1].value);
        line(L"刀具 / 刀柄  " + op.fields[3].value + L" / " + op.fields[4].value);
        line(L"转速 " + op.fields[8].value + L" rpm    进给 " + op.fields[9].value + L" mm/min");
        line(L"ap " + op.fields[10].value + L" mm    ae " + op.fields[11].value + L" mm");
        line(L"刀路预览待接入 · 使用 NX 原生视图区。", Style::Muted);
        actions({{L"改刀具和参数", [this]{editOperation();}},
                 {L"恢复模板", [this]{
                    auto& op=workflow_.operations.at(static_cast<size_t>(operation_));
                    if (!confirm(L"将所选工序恢复为演示模板默认参数？")) return;
                    const auto before=DescribeFields(op.fields);
                    const auto after=DescribeFields(op.defaults);
                    if (before==after) { show(L"已使用模板默认参数。"); return; }
                    op.fields=op.defaults; op.dirty=true;
                    workflow_.record(op.id,before,after,L"恢复演示模板参数"); rebuild();
                 }},{L"演示重算", [this]{
                    auto& ops=workflow_.operations;
                    if (!ValidOperations(ops)) { show(L"当前参数无效，演示重算未完成。"); return; }
                    for (auto& op:ops) op.dirty=false;
                    workflow_.changed(2,L"已更新模拟工序预检结果");
                    show(L"演示重算完成。NX 刀路尚未接入。"); rebuild();
                 }}});
    }
    section(L"问题与人工修复");
    for (size_t i=0;i<workflow_.issues.size();++i) {
        const auto& issue=workflow_.issues[i];
        auto severity=issue.severity==Severity::Blocker?L"阻塞":issue.severity==Severity::Warning?L"警告":L"提示";
        line(std::wstring(severity)+L" · "+issue.title, issue.handled?Style::Muted:issue.severity==Severity::Blocker?Style::Danger:Style::Label);
        add(issue.handled ? L"已处理 · 撤销" : L"查看并标记已处理",issue.handled?Style::Checked:Style::Button,
            12,y_,width_-42,25,[this,i]{
            auto& issue=workflow_.issues[i];
            const auto title=issue.title;
            if (!confirm(issue.detail + (issue.handled?L"\n撤销处理？":L"\n确认标记已处理？"))) return;
            const auto prev=issue.handled?L"已处理":L"待处理";
            issue.handled=!issue.handled;
            workflow_.record(title,prev,issue.handled?L"已处理":L"待处理",L"人工复核问题");
            rebuild();
        });
        y_ += 29;
    }
    if (!ops.empty()) {
        section(L"优化建议 · 待应用");
        line(L"演示建议  将当前工序进给降为 420 mm/min。", Style::Muted);
        actions({{L"应用演示建议", [this]{
            if (!confirm(L"将当前演示工序进给改为 420 mm/min？")) return;
            auto& op=workflow_.operations.at(static_cast<size_t>(operation_));
            const auto before=op.fields[9].value;
            if (before==L"420") {show(L"当前进给已是该演示值。");return;}
            op.fields[9].value=L"420"; op.dirty=true;
            workflow_.record(op.id,L"进给 "+before,L"进给 420",L"人工确认应用演示建议");
            rebuild();
        }}});
    }
    section(L"修复记录");
    if (workflow_.repairs.empty()) line(L"暂无修改。",Style::Muted);
    else {
        const auto& latest=workflow_.repairs.back();
        line(latest.at+L" · 当前用户 · "+latest.target,Style::Muted);
        line(latest.reason);
        actions({{L"查看修改前后与原因", [this]{
            std::wstring history;
            const auto& records=workflow_.repairs;
            for (auto i=records.rbegin();i!=records.rend() && i!=records.rbegin()+std::min<size_t>(6,records.size());++i)
                history += i->at+L" · 当前用户 · "+i->target+L"\n前 "+i->before+L"\n后 "+i->after+L"\n原因 "+i->reason+L"\n\n";
            MessageBoxW(window_,history.c_str(),L"最近修复记录（演示）",MB_OK);
        }}});
    }
}
void Panel::buildSimulation() {
    line(L"NX 实机检查状态：未运行。", Style::Muted);
    for (const auto& f:workflow_.simulation) line(f.label+L"  "+f.value);
    actions({{L"修改演示配置", [this]{
        if (EditFields(instance_,window_,L"演示机床与后处理",workflow_.simulation)) {
            workflow_.changed(3,L"修改演示后处理设置"); rebuild();
        }
    }},{L"运行演示检查", [this]{
        if (workflow_.statuses[2]!=Status::Completed) {show(L"请先通过工艺优化检查。");return;}
        if (!HasText(workflow_.simulation[2].value)) {show(L"请选择演示后处理器。");return;}
        workflow_.changed(3,L"已运行演示仿真检查");
        workflow_.demoValidated=true;
        show(L"演示结果已生成。NX 实机检查未运行。");rebuild();
    }}});
    section(L"检查详情");
    actions({{L"材料去除",[this]{simulationTab_=0;rebuild();}},
             {L"过切 / 碰撞",[this]{simulationTab_=1;rebuild();}},
             {L"机床仿真",[this]{simulationTab_=2;rebuild();}},
             {L"后处理",[this]{simulationTab_=3;rebuild();}}});
    const wchar_t* labels[]{L"材料去除",L"过切、残料、碰撞",L"机床行程、轴运动、干涉",L"NC 预览与代码检查"};
    section(labels[simulationTab_]);
    line(workflow_.demoValidated ? L"演示结果：通过（真实检查未运行）" : L"演示结果：未运行", Style::Muted);
    if (simulationTab_==0) line(L"材料去除 / IPW · 实测数据未知");
    if (simulationTab_==1) {
        line(L"过切  未运行 · 残料区域  未知");
        line(L"刀具 / 刀柄 / 夹具碰撞  未运行");
    }
    if (simulationTab_==2) line(L"轴运动 / 行程 / 机床干涉  未运行");
    if (simulationTab_==3) {
        line(L"后处理真实状态：未运行。");
        actions({{L"查看演示 NC 占位文本",[this]{
            MessageBoxW(window_,L"DEMO_bracket.txt\n\n[演示占位] 待指定后处理器及验证回执。\n这个预览只包含工序名称和状态。",
                        L"XCtool · NC 预览（演示）", MB_OK);
        }}});
    }
}
void Panel::buildExport() {
    line(L"演示输出包含 JSON 资料清单。生产发布待审核。", Style::Muted);
    section(L"选择资料");
    for (size_t i=0;i<workflow_.artifacts.size();++i) {
        const auto& a=workflow_.artifacts[i];
        add(Mark(a.selected)+a.name+L"   "+a.format, a.selected?Style::Checked:Style::Check,
            12,y_,width_-42,25,[this,i]{
            selectedArtifact_=static_cast<int>(i);
            auto& a=workflow_.artifacts[i];
            a.selected=!a.selected; workflow_.changed(4,L"资料选择变更 · "+a.name); rebuild();
        });
        y_+=28;
    }
    const auto& item=workflow_.artifacts.at(static_cast<size_t>(selectedArtifact_));
    section(L"资料预览 · " + item.name);
    line(L"预期格式  "+item.format+L"    修订 R"+std::to_wstring(workflow_.revision));
    const bool current=workflow_.manifestRevision==workflow_.revision;
    line(current?L"当前修订已生成演示资料清单":L"当前修订资料清单待生成");
    if (current) line(L"生成时间  "+workflow_.generatedAt,Style::Muted);
    actions({{L"预览", [this]{
        const auto& item=workflow_.artifacts.at(static_cast<size_t>(selectedArtifact_));
        auto info=item.name+L"\n计划格式  "+item.format+L"\n修订  "+std::to_wstring(workflow_.revision)
            +L"\n发布状态  待审核\n位置  "+DataDirectory().wstring();
        MessageBoxW(window_,info.c_str(),L"XCtool · 演示资料",MB_OK);
    }},{L"导出单项清单", [this]{
        std::wstring out;
        if (!WriteManifest(workflow_,static_cast<size_t>(selectedArtifact_),out)) {show(L"请先完成演示后处理检查。");return;}
        show(L"已写入 DEMO 单项 JSON。");
    }},{L"打开目录", [this]{
        ShellExecuteW(window_,L"open",DataDirectory().c_str(),nullptr,nullptr,SW_SHOWNORMAL);
    }}});
    actions({{L"生成勾选资料清单（演示）", [this]{
        std::wstring out;
        if (!WriteManifest(workflow_,workflow_.artifacts.size(),out)) {show(L"请完成演示验证并至少勾选一项资料。");return;}
        show(L"已写入 DEMO 资料包 JSON。"); rebuild();
    }}});
    section(L"资料完整性与审核");
    line((current?L"当前修订清单已生成":L"尚未生成当前修订清单") + std::wstring(L" · 发布待审核"));
    if (current) {
        line(Truncate(workflow_.inputManifest,55),Style::Muted);
        actions({{L"打开当前演示清单",[this]{
            ShellExecuteW(window_,L"open",workflow_.inputManifest.c_str(),nullptr,nullptr,SW_SHOWNORMAL);
        }}});
    }
}
}
