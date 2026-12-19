#include "Workflow.hpp"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <algorithm>
#include <cmath>
#include <cwchar>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace xc {
const std::array<const wchar_t*, StageCount> StageTitles{
    L"输入准备", L"特征与工艺", L"工艺优化",
    L"仿真后处理", L"资料输出"};
const std::array<const wchar_t*, StageCount> ShortTitles{
    L"输入准备", L"特征与工艺", L"工艺优化", L"仿真后处理", L"资料输出"};

const wchar_t* StatusText(Status value) {
    switch (value) {
    case Status::NotStarted: return L"未开始";
    case Status::InProgress: return L"进行中";
    case Status::NeedsReview: return L"待复核";
    case Status::Blocked: return L"阻塞";
    case Status::Completed: return L"演示已完成";
    }
    return L"未知";
}
std::wstring Now() {
    SYSTEMTIME now{};
    GetLocalTime(&now);
    wchar_t result[40]{};
    swprintf_s(result, L"%04u-%02u-%02u %02u:%02u:%02u",
               now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond);
    return result;
}
std::wstring DescribeFields(const std::vector<Field>& fields) {
    std::wstring text;
    for (const auto& field : fields) {
        if (!text.empty()) text += L"；";
        text += field.label + L" " + field.value;
    }
    return text;
}
Operation DemoOperation(unsigned serial) {
    const auto id = L"OP-" + std::to_wstring(serial);
    std::vector<Field> fields{
        {L"工序名称", L"新增工序（演示）"}, {L"类型", L"平面铣"}, {L"特征", L"F003"},
        {L"刀具", L"DEMO-T01"}, {L"刀柄", L"DEMO-ER"}, {L"直径 mm", L"10"},
        {L"刃长 mm", L"20"}, {L"伸出 mm", L"28"}, {L"转速 rpm", L"3200"},
        {L"进给 mm/min", L"480"}, {L"切深 ap mm", L"1"}, {L"切宽 ae mm", L"3"},
        {L"侧壁余量 mm", L"0.2"}, {L"底面余量 mm", L"0.2"},
        {L"进刀", L"斜坡"}, {L"退刀", L"抬刀"}, {L"连接", L"安全面"},
        {L"策略来源", L"演示模板"}};
    return {id, L"OP10", fields, fields, true};
}

Workflow::Workflow() : statuses{Status::InProgress, Status::NotStarted, Status::NotStarted,
                                Status::NotStarted, Status::NotStarted} {
    checks[0] = {{L"模型文件已确认"}, {L"加工要求已确认"}, {L"基准和 MCS/WCS 已确认"},
                 {L"安全平面已确认"}, {L"毛坯已确认"}, {L"机床已选择"}, {L"刀具库已选择"}, {L"夹具库已选择"}};
    checks[1] = {{L"要求的加工区域已核对"}, {L"未识别特征已处理或豁免"},
                 {L"工艺模板和加工链已审核"}, {L"缺失要求已确认"}};
    checks[2] = {{L"装夹与工序顺序已核对"}, {L"刀具与参数已核对"},
                 {L"阻塞项已处理"}, {L"警告已确认"}};
    checks[3] = {{L"已查看演示材料去除"}, {L"已查看演示过切和碰撞"},
                 {L"已查看演示机床仿真"}, {L"已选择演示后处理器"}, {L"已审核演示 NC 文本"}};
    checks[4] = {{L"已选择资料项"}, {L"演示资料版本一致"},
                 {L"已生成并检查演示清单"}, {L"已审核演示交付"}};
    preparation = {
        {L"输入文件", {{L"模型（STEP/PRT）", L"DEMO_bracket.prt"}, {L"图纸（PDF/DWG/DXF）", L"DEMO_bracket.pdf"},
                      {L"辅助资料", L"—"}, {L"文件版本与状态", L"A · 演示文件，待确认"}}},
        {L"加工任务", {{L"零件名称", L"支架零件"}, {L"零件编号", L"DEMO-PART-001"}, {L"材料", L"6061-T6（演示）"},
                      {L"数量", L"10"}, {L"单位", L"mm"}, {L"图纸版本", L"A"},
                      {L"尺寸公差", L"待确认"}, {L"形位公差", L"待确认"}, {L"粗糙度", L"待确认"},
                      {L"表面处理", L"待确认"}, {L"特殊要求", L"待确认"}, {L"要求来源", L"人工录入（演示）"}}},
        {L"基准与坐标", {{L"几何与摆正状态", L"待确认（演示）"}, {L"基准点 / 面", L"基准点 A"},
                        {L"MCS 原点", L"0, 0, 0"}, {L"X 方向", L"1, 0, 0"}, {L"Y 方向", L"0, 1, 0"},
                        {L"Z 方向", L"0, 0, 1"}, {L"WCS 与 MCS", L"演示重合 · 待确认"}}},
        {L"安全平面", {{L"方向", L"+Z"}, {L"当前偏置 mm", L"50"}, {L"建议值 mm", L"待确认"}}},
        {L"毛坯", {{L"类型", L"自动包容块"}, {L"尺寸 L × W × H mm", L"150 × 100 × 40"},
                   {L"+X / -X 余量 mm", L"2 / 2"}, {L"+Y / -Y 余量 mm", L"2 / 2"},
                   {L"+Z / -Z 余量 mm", L"2 / 2"}, {L"材料", L"6061-T6（演示）"}}},
        {L"加工资源", {{L"机床", L"DEMO_3AXIS_VMC"}, {L"刀具库", L"DEMO_TOOL_LIBRARY"},
                       {L"夹具库", L"DEMO_FIXTURE_LIBRARY"}, {L"资源版本", L"DEMO-v1"}}}};
    features = {
        {L"F001", L"孔", L"Ø8 × 16 mm", L"OP10 / +Z", L"NX FBM（演示）", L"DEMO_HOLE_STANDARD",
         L"点钻 → 钻孔", L"DEMO-T04", L"圆柱面和孔轴", L"", 4},
        {L"F002", L"腔", L"52 × 28 × 9 mm", L"OP10 / +Z", L"XCtool 规则（演示）", L"DEMO_POCKET_ROUGH_FINISH",
         L"型腔粗铣 → 精加工", L"DEMO-T02", L"底面和侧壁", L"缺失底面公差", 1},
        {L"F003", L"平面", L"118 × 68 mm", L"OP10 / +Z", L"NX FBM（演示）", L"DEMO_FACE_MILL",
         L"面铣", L"DEMO-T01", L"平面法向", L"", 3},
        {L"F004", L"槽", L"22 × 10 mm", L"OP10 / +Z", L"待人工确认", L"",
         L"", L"", L"演示未识别记录", L"槽边界待确认", 1},
        {L"F005", L"外形", L"130 × 80 mm", L"OP20 / -Z", L"人工（演示）", L"DEMO_PROFILE",
         L"轮廓铣", L"DEMO-T02", L"已知外轮廓", L"", 1},
        {L"F006", L"曲面", L"R6 mm", L"OP20 / -Z", L"ML（演示）", L"DEMO_SURFACE",
         L"曲面精加工", L"DEMO-T05", L"区域曲率", L"", 2},
        {L"F007", L"倒角 / 螺纹", L"C0.5 mm", L"OP20 / -Z", L"人工（演示）", L"DEMO_CHAMFER",
         L"倒角", L"DEMO-T06", L"已知倒角需求", L"", 2}};
    const wchar_t* names[]{L"面铣", L"型腔粗加工", L"型腔精加工", L"钻孔", L"翻面轮廓"};
    const wchar_t* refs[]{L"F003", L"F002", L"F002", L"F001", L"F005"};
    for (unsigned i = 0; i < 5; ++i) {
        auto op = DemoOperation((i + 1) * 10);
        op.fields[0].value = names[i];
        op.fields[2].value = refs[i];
        op.fields[3].value = L"DEMO-T0" + std::to_wstring(i + 1);
        if (i == 4) op.setup = L"OP20";
        op.defaults = op.fields;
        op.dirty = false;
        operations.push_back(std::move(op));
    }
    issues = {{Severity::Blocker,L"型腔进刀待复核",L"确认演示进刀方案并标记处理。"},
              {Severity::Warning,L"夹具余量待确认",L"确认演示夹具与刀柄的间隙。"},
              {Severity::Info,L"可整理换刀顺序",L"比较同装夹下的刀具使用顺序。"}};
    artifacts = {{L"NC 程序", L"NC", true}, {L"装夹图", L"PDF / PNG", true},
                 {L"刀具清单", L"CSV / XLSX", true}, {L"工序卡", L"PDF", true},
                 {L"作业指导书", L"PDF"}, {L"仿真报告", L"PDF", true},
                 {L"首件检测表", L"XLSX / PDF"}, {L"加工工艺卡", L"PDF / XLSX"}};
    simulation = {{L"目标机床", L"DEMO_3AXIS_VMC"}, {L"控制系统", L"DEMO 控制器"},
                  {L"后处理器及版本", L"DEMO_POST v1"}, {L"NC 候选名", L"DEMO_bracket.txt"},
                  {L"仿真范围", L"OP10、OP20（演示）"}};
}

void Workflow::fillDemoRequirements() {
    auto& fields = preparation[1].fields;
    fields[6].value = L"±0.10 mm（演示）";
    fields[7].value = L"垂直度 0.10 mm（演示）";
    fields[8].value = L"Ra 3.2（演示）";
    fields[9].value = L"无（演示）";
    fields[10].value = L"去毛刺（演示）";
    preparation[2].fields[0].value = L"模型与摆正待人工确认";
    preparation[3].fields[2].value = L"50（演示）";
    changed(0, L"载入演示加工要求，等待逐项人工确认");
}
void Workflow::visit(int index) {
    if (index < 0 || index > furthest || index >= StageCount) return;
    stage = index;
    if (statuses[stage] == Status::NotStarted) statuses[stage] = Status::InProgress;
}
void Workflow::changed(int fromStage, const std::wstring& event) {
    dirty = true;
    ++revision;
    manifestRevision = 0;
    if (fromStage <= 3) demoValidated = false;
    for (int index = fromStage; index < StageCount; ++index) {
        for (auto& check : checks[index]) check.confirmed = false;
        if (index <= furthest) statuses[index] = Status::NeedsReview;
    }
    log(event);
}
void Workflow::setCheck(size_t index, bool confirmed) {
    if (index >= checks[stage].size() || checks[stage][index].confirmed == confirmed) return;
    checks[stage][index].confirmed = confirmed;
    dirty = true;
    statuses[stage] = Status::NeedsReview;
    for (int i = stage + 1; i <= furthest; ++i) {
        statuses[i] = Status::NeedsReview;
        for (auto& check : checks[i]) check.confirmed = false;
    }
    log((confirmed ? L"已确认 " : L"撤销确认 ") + checks[stage][index].label);
}
bool ValidOperations(const std::vector<Operation>& operations) {
    if (operations.empty()) return false;
    return std::all_of(operations.begin(), operations.end(), [](const Operation& op) {
        if (op.fields.size() != 18 || op.fields[0].value.empty() || op.fields[3].value.empty()) return false;
        for (size_t i = 5; i <= 13; ++i) {
            const auto& text = op.fields[i].value;
            wchar_t* end = nullptr;
            const auto value = wcstod(text.c_str(), &end);
            if (end == text.c_str() || *end || !std::isfinite(value) || value < 0 || (i < 12 && value == 0)) return false;
        }
        return true;
    });
}
std::wstring Workflow::blocker() const {
    for (int i = 0; i < stage; ++i)
        if (statuses[i] != Status::Completed) return std::wstring(L"请先复核「") + StageTitles[i] + L"」。";
    if (stage == 0) {
        const auto& requirements = preparation[1].fields;
        for (size_t i = 6; i <= 10; ++i)
            if (requirements[i].value.empty() || requirements[i].value == L"待确认")
                return L"请填写加工要求或载入演示要求：" + requirements[i].label;
        for (size_t group = 0; group < preparation.size(); ++group)
            for (size_t field = 0; field < preparation[group].fields.size(); ++field) {
                if (group == 0 && field > 1) continue;
                if (preparation[group].fields[field].value.find_first_not_of(L" \t\r\n") == std::wstring::npos)
                    return L"请填写 " + preparation[group].fields[field].label + L"。";
            }
    }
    if (stage == 1 && std::any_of(features.begin(), features.end(), [](const auto& f) { return !f.reviewed; }))
        return L"逐项审核特征，未识别或未匹配的特征需要人工处理说明。";
    if (stage == 2) {
        if (!ValidOperations(operations)) return L"请核对工序、刀具和参数数值。";
        if (std::any_of(issues.begin(), issues.end(), [](const auto& i) { return !i.handled && i.severity == Severity::Blocker; }))
            return L"仍有未处理的阻塞问题。";
        if (std::any_of(operations.begin(), operations.end(), [](const auto& op) { return op.dirty; }))
            return L"工序修改后需要重新计算演示结果。";
    }
    if (stage == 3 && (!demoValidated || simulation[2].value.empty()))
        return L"请选择演示后处理器并运行演示检查。";
    if (stage == 4 && manifestRevision != revision)
        return L"请为当前修订生成演示资料清单。";
    for (const auto& check : checks[stage]) if (!check.confirmed) return L"待确认：" + check.label;
    return L"";
}
bool Workflow::advance(std::wstring& reason) {
    reason = blocker();
    if (!reason.empty()) {
        statuses[stage] = Status::Blocked;
        dirty = true;
        log(reason);
        return false;
    }
    statuses[stage] = Status::Completed;
    dirty = true;
    log(std::wstring(L"演示阶段检查完成 · ") + StageTitles[stage]);
    if (stage + 1 < StageCount) {
        furthest = std::max(furthest, stage + 1);
        visit(stage + 1);
    }
    return true;
}
void Workflow::record(const std::wstring& target, const std::wstring& before,
                      const std::wstring& after, const std::wstring& reason) {
    if (before == after) return;
    repairs.push_back({Now(), target, before, after, reason});
    changed(2, L"当前用户 · " + target + L" · " + reason);
}
void Workflow::log(const std::wstring& event) {
    events.push_back(Now() + L"  " + event);
    if (events.size() > 150) events.erase(events.begin());
    AppendLog(event);
}

std::filesystem::path DataDirectory() {
    wchar_t buffer[32768]{};
    const DWORD count = GetEnvironmentVariableW(L"LOCALAPPDATA", buffer, 32768);
    if (!count || count >= 32768) throw std::runtime_error("LOCALAPPDATA unavailable");
    auto path = std::filesystem::path(buffer) / L"XCtoolWorkbench";
    std::filesystem::create_directories(path);
    return path;
}
static std::string Utf8(const std::wstring& value) {
    if (value.empty()) return {};
    const auto count = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value.data(),
                      static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    if (!count) throw std::runtime_error("UTF-8 conversion failed");
    std::string out(static_cast<size_t>(count), '\0');
    WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value.data(),
                        static_cast<int>(value.size()), out.data(), count, nullptr, nullptr);
    return out;
}
static std::string Json(const std::wstring& value) {
    std::string out = "\"";
    constexpr char hex[] = "0123456789abcdef";
    for (const auto c : Utf8(value)) {
        const auto code = static_cast<unsigned char>(c);
        if (c == '\\' || c == '"') { out += '\\'; out += c; }
        else if (code < 32) { out += "\\u00"; out += hex[code >> 4]; out += hex[code & 15]; }
        else out += c;
    }
    return out + '"';
}
void AppendLog(const std::wstring& event) {
    try {
        std::ofstream file(DataDirectory() / L"workbench.log", std::ios::binary | std::ios::app);
        file << Utf8(Now() + L"  " + event) << "\r\n";
    } catch (...) { OutputDebugStringW(L"XCtool: could not write the session log.\n"); }
}
bool WriteManifest(Workflow& w, size_t single, std::wstring& outputPath) {
    if (w.statuses[3] != Status::Completed || !w.demoValidated) return false;
    const bool isSingle = single < w.artifacts.size();
    const auto path = DataDirectory() /
        (L"DEMO_r" + std::to_wstring(w.revision) +
         (isSingle ? L"_artifact_" + std::to_wstring(single + 1) : L"_package") + L".json");
    const auto timestamp = Now();
    std::ostringstream payload;
    payload << "{\n  \"mode\": \"DEMO\",\n  \"production_release\": false,\n  \"project_revision\": "
            << w.revision << ",\n  \"created_at\": " << Json(timestamp)
            << ",\n  \"operator\": " << Json(L"当前用户")
            << ",\n  \"part\": " << Json(w.preparation[1].fields[0].value)
            << ",\n  \"contents\": [";
    size_t count = 0;
    for (size_t i = 0; i < w.artifacts.size(); ++i) {
        const auto& item = w.artifacts[i];
        if (isSingle ? i != single : !item.selected) continue;
        payload << (count++ ? ",\n" : "\n") << "    {\"name\": " << Json(item.name)
                << ", \"planned_format\": " << Json(item.format)
                << ", \"status\": \"DEMO_METADATA_ONLY\"}";
    }
    if (!count) return false;
    payload << "\n  ]\n}\n";
    auto temporary = path;
    temporary += L"." + std::to_wstring(GetCurrentProcessId()) + L".tmp";
    std::ofstream file(temporary, std::ios::binary | std::ios::trunc);
    file << payload.str();
    file.close();
    if (!file || !MoveFileExW(temporary.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(temporary.c_str());
        return false;
    }
    outputPath = path.wstring();
    if (!isSingle) {
        w.manifestRevision = w.revision;
        w.generatedAt = timestamp;
        w.inputManifest = outputPath;
        w.dirty = true;
    }
    w.log(L"已输出演示清单 · " + outputPath);
    return true;
}
}
