#include "Panel.hpp"
#include <commctrl.h>
#include <iostream>
#include <stdexcept>

namespace {
struct ControlSearch { const std::wstring& expected; HWND found = nullptr; };
HWND FindControl(HWND parent, const std::wstring& label) {
    ControlSearch search{label};
    EnumChildWindows(parent, [](HWND hwnd, LPARAM lParam) -> BOOL {
        auto& search = *reinterpret_cast<ControlSearch*>(lParam);
        wchar_t text[1024]{};
        GetWindowTextW(hwnd,text,1024);
        if (text != search.expected) return TRUE;
        search.found = hwnd;
        return FALSE;
    }, reinterpret_cast<LPARAM>(&search));
    return search.found;
}
void Expect(bool pass, const char* why) { if (!pass) throw std::runtime_error(why); }
void Invoke(HWND root, const std::wstring& title) {
    const auto target = FindControl(root,title);
    Expect(target && IsWindowEnabled(target),"missing or disabled UI control");
    SendMessageW(GetParent(target), WM_COMMAND, MAKEWPARAM(0, BN_CLICKED), reinterpret_cast<LPARAM>(target));
}
void Confirm(HWND root, xc::Workflow& model) {
    for (const auto& check : model.checks[model.stage]) if (!check.confirmed)
        Invoke(root,L"☐  "+check.label);
}
}
int main() {
    try {
        wchar_t folder[32768]{};
        Expect(GetTempPathW(32768,folder)!=0,"temp path");
        const auto isolated = std::filesystem::path(folder) /
            (L"XCtoolPanelTest-"+std::to_wstring(GetCurrentProcessId())+L"-"+std::to_wstring(GetTickCount64()));
        SetEnvironmentVariableW(L"LOCALAPPDATA",isolated.c_str());
        INITCOMMONCONTROLSEX common{sizeof(common),ICC_STANDARD_CLASSES};
        InitCommonControlsEx(&common);
        xc::Workflow model;
        const auto instance = GetModuleHandleW(nullptr);
        const auto parent = CreateWindowExW(0,L"STATIC",L"XCtool test host",WS_OVERLAPPEDWINDOW,
                                             CW_USEDEFAULT,CW_USEDEFAULT,430,800,nullptr,nullptr,instance,nullptr);
        Expect(parent!=nullptr,"test host window");
        bool hidden=false;
        xc::Panel panel(model,[]{return xc::NxContext{true,L"2412.1700",L"TEST_PART"};},[&]{hidden=true;});
        auto window=panel.create(instance,parent);
        Expect(window!=nullptr,"panel child");
        SetWindowPos(window,nullptr,0,0,340,700,SWP_NOZORDER);
        Expect(FindControl(window,L"NX 2412.1700 · TEST_PART")!=nullptr,"connection text");
        const HWND lastStage=FindControl(window,L"5\n资料输出");
        RECT r{}, p{};
        Expect(lastStage && GetWindowRect(lastStage,&r) && GetWindowRect(window,&p) && r.right <= p.right,
            "five steps fit at 340 logical px at 100% DPI");
        Invoke(window,L"隐藏");
        Expect(hidden,"hide callback");
        Invoke(window,L"下一步");
        Expect(model.stage==0 && model.statuses[0]==xc::Status::Blocked,"G1 blocked in panel");
        Invoke(window,L"载入演示加工要求");
        Confirm(window,model);
        Invoke(window,L"下一步");
        Expect(model.stage==1 && FindControl(window,L"工艺匹配"),"feature page enter");
        Invoke(window,L"确认该特征");
        Expect(model.features[0].reviewed,"feature action");
        for(auto& feature:model.features) {feature.reviewed=true;feature.missing.clear();}
        Confirm(window,model);
        Invoke(window,L"下一步");
        Expect(model.stage==2,"optimization page enter");
        const auto initialOp=model.operations[0].id;
        Invoke(window,L"下移");
        Expect(model.operations[1].id==initialOp && model.operations[1].dirty && !model.repairs.empty(),"queue update");
        Invoke(window,L"演示重算");
        Expect(!model.operations[1].dirty,"recalculation action");
        model.issues[0].handled=true;
        Confirm(window,model);
        Invoke(window,L"下一步");
        Expect(model.stage==3,"simulation page enter");
        Invoke(window,L"运行演示检查");
        Expect(model.demoValidated,"demo check action");
        Confirm(window,model);
        Invoke(window,L"下一步");
        Expect(model.stage==4,"export page enter");
        Invoke(window,L"生成勾选资料清单（演示）");
        Expect(std::filesystem::is_regular_file(model.inputManifest),"manifest action");
        Confirm(window,model);
        Invoke(window,L"完成演示");
        Expect(model.statuses[4]==xc::Status::Completed,"final panel state");
        Invoke(window,L"保存草稿");
        Expect(!model.dirty,"save action");
        panel.destroy();
        xc::Workflow online;
        unsigned long tag=31;
        xc::Panel live(online,[&]{return xc::NxContext{true,L"2412",L"PART",tag};},[]{});
        std::wstring last;int liveCalls=0;
        live.connect([&](auto action,auto,auto){++liveCalls;last=action;return std::wstring(L"\\tresult");});
        auto liveWindow=live.create(instance,parent);
        SetWindowPos(liveWindow,nullptr,0,0,340,700,SWP_NOZORDER);
        Expect(FindControl(liveWindow,L"打开教学示例") && !FindControl(liveWindow,L"解除等待"),"example visible without manual release");
        Invoke(liveWindow,L"帮助");
        Expect(last==L"v4.help","illustrated help route");
        Invoke(liveWindow,L"设置毛坯（NX）");
        Expect(last==L"v4.stock","stock button invokes native stock route");
        Invoke(liveWindow,L"优化面");
        Expect(last==L"v4.optimize_faces","native face optimizer");
        Invoke(liveWindow,L"切换加工基准");
        Expect(last==L"v4.mcs_list" && FindControl(liveWindow,L"确认使用此基准"),"MCS selection");
        Invoke(liveWindow,L"原生 MCS");
        Expect(last==L"v4.native_origin","preserve manual MCS editing");
        Invoke(liveWindow,L"设置加工零点");
        Expect(last==L"v4.origin_pick","datum button invokes graphical native command without numeric draft");
        Invoke(liveWindow,L"设置安全平面");
        Expect(last==L"v4.clearance_pick","clearance button invokes NX dialog without numeric draft");
        Invoke(liveWindow,L"选择零件");
        Expect(last==L"v4.select_part","v4 part action");
        Invoke(liveWindow,L"选择刀具库");
        Expect(last==L"v4.library_list","explicit library selection");
        Expect(FindControl(liveWindow,L"确认使用"),"library confirm button");
        Invoke(liveWindow,L"查看刀具");
        Expect(last==L"v4.tools","standalone tool list");
        const auto stage=online.stage;
        Invoke(liveWindow,L"XCTOOL");
        Expect(last==L"v4.provider" && online.stage==stage,"source keeps shared task");
        Invoke(liveWindow,L"选择刀具库");
        Expect(last==L"v4.library_list","XC library confirmation route");
        Invoke(liveWindow,L"特征与工艺");
        Expect(FindControl(liveWindow,L"XCTOOL 自动编程") && !FindControl(liveWindow,L"模圣自动编程"),"XC provider labels");
        Expect(FindControl(liveWindow,L"切换加工基准")!=nullptr,"MCS selection on programming page");
        Invoke(liveWindow,L"显示本批刀路");
        Expect(last==L"v4.show_current","display current paths");
        Invoke(liveWindow,L"定位残料面");
        Expect(last==L"v4.stock_faces","locate material");
        Invoke(liveWindow,L"查看本批检查报告");
        Expect(last==L"v4.current_report","current-part inspection results");
        Invoke(liveWindow,L"打开工序模板");
        Expect(last==L"v4.methods" && FindControl(liveWindow,L"确认使用此模板"),"XC template confirmation route");
        Expect(FindControl(liveWindow,L"模圣（外部）") && !IsWindowEnabled(FindControl(liveWindow,L"模圣（外部）")),"external plugin disabled");
        Invoke(liveWindow,L"特征与工艺");
        Invoke(liveWindow,L"打开特征几何");
        Expect(last==L"v4.recognize","recognition route");
        Invoke(liveWindow,L"工艺优化");
        Invoke(liveWindow,L"查看问题");
        Expect(last==L"v4.issues","issues readback");
        Invoke(liveWindow,L"更多设置");
        Invoke(liveWindow,L"预览刀号分配");
        Expect(last==L"v4.plan_numbers","review tool allocation");
        Invoke(liveWindow,L"仿真后处理");
        Expect(last==L"v4.posts","post selection");
        Invoke(liveWindow,L"资料输出");
        Expect(last==L"v4.receipt","batch evidence");
        Expect(FindControl(liveWindow,L"生成资料包"),"one package action");
        const int beforePassive=liveCalls;
        ++tag;live.refreshContext();
        MSG pending{};
        while(PeekMessageW(&pending,nullptr,0,0,PM_REMOVE)){TranslateMessage(&pending);DispatchMessageW(&pending);}
        Expect(liveCalls==beforePassive,"work-part changes never enter Python from nested NX event pumps");
        SendMessageW(liveWindow,WM_APP+71,0,0);
        Expect(liveCalls==beforePassive,"retired deferred messages do not reenter Session.Execute");
        Invoke(liveWindow,L"刷新结果");
        Expect(liveCalls>beforePassive && last==L"v4.refresh","explicit refresh still reads the new work part");
        Expect(online.stage==0,"reset stage on part tag change");
        live.destroy();
        DestroyWindow(parent);
        std::wcout<<L"PASS: native HWND controls, 340px layout, five stage transitions, reordering, demo validation, manifest and draft.\n";
        return 0;
    } catch(const std::exception& e) {
        std::cerr<<"FAIL: "<<e.what()<<"\n";
        return 1;
    }
}