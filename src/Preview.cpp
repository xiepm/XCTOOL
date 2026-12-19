#include "Panel.hpp"
#include <commctrl.h>

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR, int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    INITCOMMONCONTROLSEX controls{sizeof(controls),ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&controls);
    xc::Workflow workflow;
    try { xc::LoadDraft(workflow); }
    catch (...) { xc::AppendLog(L"独立预览无法读取草稿目录"); }
    xc::Panel panel(workflow, []{ return xc::NxContext{}; }, {});
    const auto window = panel.create(instance);
    if (!window) return 1;
    ShowWindow(window,show);
    UpdateWindow(window);
    MSG message{};
    while (GetMessageW(&message,nullptr,0,0)>0) if (!IsDialogMessageW(window,&message)) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return static_cast<int>(message.wParam);
}
