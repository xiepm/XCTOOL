#include "Panel.hpp"
#include "Dialogs.hpp"
#include <algorithm>
#include <commctrl.h>
#include <shellapi.h>
#include <stdexcept>

namespace xc {
namespace {
constexpr wchar_t PanelClass[] = L"XCtoolWorkbench.Panel";
constexpr wchar_t BodyClass[] = L"XCtoolWorkbench.Body";
constexpr COLORREF Navy = RGB(18, 59, 99), Blue = RGB(23, 105, 170);
constexpr COLORREF TextColor = RGB(31, 41, 55), MutedColor = RGB(81, 101, 124);
constexpr COLORREF Surface = RGB(255,255,255), Background = RGB(244,247,250);
constexpr COLORREF Border = RGB(205,219,231), Pale = RGB(227,240,252);
constexpr COLORREF Green = RGB(20,117,75), Red = RGB(181,47,60);

HWND Control(HWND parent, const wchar_t* cls, const wchar_t* title, DWORD style, int id = 0) {
    return CreateWindowExW(0, cls, title, WS_CHILD | WS_VISIBLE | style,
        0, 0, 0, 0, parent, reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)), nullptr, nullptr);
}
std::wstring Short(const std::wstring& s, size_t limit) {
    return s.size() <= limit ? s : s.substr(0, limit - 1) + L"…";
}
void Fill(HDC dc, RECT rectangle, COLORREF color) {
    const auto brush = CreateSolidBrush(color);
    FillRect(dc, &rectangle, brush);
    DeleteObject(brush);
}
}

Panel::Panel(Workflow& workflow, std::function<NxContext()> readNx, std::function<void()> hide)
    : workflow_(workflow), readNx_(std::move(readNx)), hide_(std::move(hide)) {}
Panel::~Panel() { destroy(); }
bool Panel::Register(HINSTANCE module) {
    WNDCLASSEXW type{sizeof(type)};
    type.style = CS_HREDRAW | CS_VREDRAW;
    type.hInstance = module; type.hCursor = LoadCursor(nullptr, IDC_ARROW);
    type.lpfnWndProc = WindowProc; type.lpszClassName = PanelClass;
    if (!RegisterClassExW(&type) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return false;
    type.lpfnWndProc = BodyProc; type.lpszClassName = BodyClass;
    return RegisterClassExW(&type) || GetLastError() == ERROR_CLASS_ALREADY_EXISTS;
}
HWND Panel::create(HINSTANCE module, HWND parent) {
    instance_ = module;
    if (!Register(module)) return nullptr;
    if (parent)
        return CreateWindowExW(WS_EX_CONTROLPARENT, PanelClass, L"XCtool 工作台",
            WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN | WS_CLIPSIBLINGS,
            0, 0, 1, 1, parent, nullptr, module, this);
    return CreateWindowExW(WS_EX_CONTROLPARENT, PanelClass, L"XCtool 工作台 · 独立演示",
            WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN, CW_USEDEFAULT, CW_USEDEFAULT,
            505, 840, nullptr, nullptr, module, this);
}
void Panel::destroy() { if (window_ && IsWindow(window_)) DestroyWindow(window_); }
void Panel::refreshContext() {
    const auto incoming = readNx_ ? readNx_() : NxContext{};
    const bool changed = incoming.tag != context_.tag || incoming.part != context_.part || incoming.connected != context_.connected;
    context_ = incoming;
    if (live_ && changed) {
        liveRows_.clear(); selected_=-1; resultKind_.clear(); banner_.clear(); library_.clear();
        // A work-part callback can run inside another NX Session.Execute. Never
        // post an automatic Python call: NX's nested message pump may execute it
        // before the outer interpreter has returned (JAM ObjectManager fault).
        toolLibraryStatus_=L"当前刀库：切换部件后将在下次操作读取";
        workflow_.stage=0;
    }
    if (window_ && changed && (live_ || workflow_.stage == 0)) rebuild();
    if (window_) refreshShell();
}
LRESULT CALLBACK Panel::WindowProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    auto* self = reinterpret_cast<Panel*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    if (msg == WM_NCCREATE) {
        self = static_cast<Panel*>(reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams);
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(self));
        self->window_ = hwnd;
    }
    if (!self) return DefWindowProcW(hwnd, msg, wp, lp);
    try { return self->message(hwnd, msg, wp, lp); }
    catch (...) {
        AppendLog(L"工作台界面处理失败");
        if (msg == WM_CREATE) return -1;
        self->show(L"界面操作失败，请查看日志。");
        return 0;
    }
}
LRESULT CALLBACK Panel::BodyProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    auto* self = reinterpret_cast<Panel*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    if (msg == WM_NCCREATE) {
        self = static_cast<Panel*>(reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams);
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(self));
    }
    return self ? self->message(hwnd, msg, wp, lp) : DefWindowProcW(hwnd, msg, wp, lp);
}
void Panel::fonts() {
    auto old = font_, oldHeading = heading_;
    font_ = CreateFontW(-px(13),0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Microsoft YaHei UI");
    heading_ = CreateFontW(-px(17),0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Microsoft YaHei UI");
    EnumChildWindows(window_, [](HWND control, LPARAM argument) -> BOOL {
        auto* self = reinterpret_cast<Panel*>(argument);
        SendMessageW(control, WM_SETFONT, reinterpret_cast<WPARAM>(control == self->title_ ? self->heading_ : self->font_), TRUE);
        return TRUE;
    }, reinterpret_cast<LPARAM>(this));
    if (old) DeleteObject(old);
    if (oldHeading) DeleteObject(oldHeading);
}
void Panel::initControls() {
    paper_ = CreateSolidBrush(Surface);
    background_ = CreateSolidBrush(Background);
    title_ = Control(window_, L"STATIC", L"XCtool  工作台", SS_CENTERIMAGE);
    nxStatus_ = Control(window_, L"STATIC", L"", SS_CENTERIMAGE | SS_ENDELLIPSIS);
    draftStatus_ = Control(window_, L"STATIC", L"", SS_CENTERIMAGE | SS_ENDELLIPSIS);
    help_ = Control(window_, L"BUTTON", L"帮助", WS_TABSTOP | BS_OWNERDRAW);
    if (hide_) hideButton_ = Control(window_, L"BUTTON", L"隐藏", WS_TABSTOP | BS_OWNERDRAW);
    providerLabel_ = Control(window_, L"STATIC", L"功能来源", SS_CENTERIMAGE);
    providers_[0]=Control(window_, L"BUTTON", L"模圣", WS_TABSTOP | BS_OWNERDRAW);
    providers_[1]=Control(window_, L"BUTTON", L"XCTOOL", WS_TABSTOP | BS_OWNERDRAW);
    EnableWindow(providers_[0],FALSE);
    SetWindowTextW(providers_[0], L"模圣（外部）");
    for (auto& stage : stages_) stage = Control(window_, L"BUTTON", L"", WS_TABSTOP | BS_OWNERDRAW);
    body_ = CreateWindowExW(WS_EX_CONTROLPARENT, BodyClass, L"阶段内容",
            WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN | WS_VSCROLL,
            0,0,1,1,window_,nullptr,instance_,this);
    const wchar_t* foot[]{L"上一步", L"保存草稿", L"检查阶段", L"下一步"};
    for (size_t i = 0; i < footer_.size(); ++i)
        footer_[i] = Control(window_, L"BUTTON", foot[i], BS_OWNERDRAW | WS_TABSTOP);
    footerStatus_ = Control(window_, L"STATIC", L"", SS_CENTERIMAGE | SS_ENDELLIPSIS);
    fonts();
    refreshContext();
}
void Panel::refreshShell() {
    if (live_) {
        SetWindowTextW(nxStatus_,(L"NX "+context_.version+L"  ·  "+(context_.part.empty()?L"未打开部件":context_.part)).c_str());
        SetWindowTextW(draftStatus_, L"XCTOOL 独立版 · NX 2412 · v0.9.8 Preview");
        for (int i=0;i<StageCount;++i) {
            SetWindowTextW(stages_[i],ShortTitles[i]);
            EnableWindow(stages_[i],i<5);
            InvalidateRect(stages_[i],nullptr,FALSE);
        }
        const wchar_t* foot[]{L"上一步",L"保存",L"刷新结果",L"下一步"};
        for (int i=0;i<4;++i) SetWindowTextW(footer_[i],foot[i]);
        EnableWindow(footer_[0],workflow_.stage>0);
        EnableWindow(footer_[3],workflow_.stage<4);
        SetWindowTextW(footerStatus_,banner_.empty()?L"实时模式 · 不自动保存零件":banner_.c_str());
        return;
    }
    const auto task = workflow_.preparation[1].fields[0].value;
    std::wstring connection = context_.connected
        ? L"NX " + context_.version + (context_.part.empty() ? L" · 当前无工作部件" : L" · " + context_.part)
        : L"独立预览 · NX 未连接";
    SetWindowTextW(nxStatus_, connection.c_str());
    const auto draft = workflow_.dirty ? L"未保存" : workflow_.savedAt.empty() ? L"演示草稿" : L"已保存";
    SetWindowTextW(draftStatus_, (L"演示数据  ·  " + task + L"  ·  " + draft).c_str());
    for (int i = 0; i < StageCount; ++i) {
        SetWindowTextW(stages_[i], (std::to_wstring(i + 1) + L"\n" + ShortTitles[i]).c_str());
        EnableWindow(stages_[i], i <= workflow_.furthest);
        InvalidateRect(stages_[i], nullptr, FALSE);
    }
    EnableWindow(footer_[0], workflow_.stage > 0);
    SetWindowTextW(footer_[3], workflow_.stage == 4 ? L"完成演示" : L"下一步");
    SetWindowTextW(footerStatus_, (banner_.empty() ?
        std::wstring(L"当前阶段 · ") + StatusText(workflow_.statuses[workflow_.stage]) : banner_).c_str());
}
void Panel::layout(bool rebuildContent) {
    RECT rect{};
    GetClientRect(window_, &rect);
    width_ = logical(rect.right);
    height_ = logical(rect.bottom);
    const int gap = 5, gutter = 12, top = 166, bottom = std::max(top + 1, height_ - 68);
    auto move = [this](HWND control, int x, int y, int w, int h) {
        if (control) MoveWindow(control, px(x), px(y), px(std::max(1,w)), px(std::max(1,h)), TRUE);
    };
    move(title_, gutter, 6, width_ - 122, 25);
    move(help_, width_ - (hide_ ? 108 : 59), 7, 47, 23);
    move(hideButton_, width_ - 56, 7, 44, 23);
    move(nxStatus_, gutter, 32, width_ - 24, 22);
    move(draftStatus_, gutter, 55, width_ - 24, 17);
    move(providerLabel_,gutter,76,65,29);
    const int sourceWidth=(width_-100)/2;
    for(int i=0;i<2;++i) move(providers_[i],80+i*(sourceWidth+5),76,sourceWidth,29);
    const int stageWidth = (width_ - 2 * gutter - (StageCount - 1) * gap) / StageCount;
    for (int i = 0; i < StageCount; ++i)
        move(stages_[i], gutter + i * (stageWidth + gap), 113, stageWidth, 45);
    move(body_, 0, top, width_, bottom - top);
    const int footWidth = (width_ - 2 * gutter - 3 * gap) / 4;
    for (int i = 0; i < 4; ++i) move(footer_[i], gutter + i * (footWidth + gap), height_ - 58, footWidth, 28);
    move(footerStatus_, gutter, height_ - 26, width_ - 2*gutter, 19);
    if (rebuildContent) rebuild();
}
LRESULT Panel::message(HWND hwnd, UINT message, WPARAM wp, LPARAM lp) {
    const bool body = hwnd != window_;
    if(message==WM_APP+71 && !body) return 0; // retired passive Python refresh
    switch (message) {
    case WM_CREATE:
        if (!body) { dpi_ = GetDpiForWindow(hwnd); initControls(); layout(true); }
        return 0;
    case WM_SHOWWINDOW: if (!body && wp) refreshContext(); break;
    case WM_SIZE:
        if (!body && body_) layout(true);
        return 0;
    case WM_DPICHANGED:
    case WM_DPICHANGED_AFTERPARENT:
        if (!body && body_) {
            dpi_ = GetDpiForWindow(window_);
            fonts();
            if (message == WM_DPICHANGED && !GetParent(window_)) {
                const auto& r = *reinterpret_cast<RECT*>(lp);
                SetWindowPos(window_, nullptr, r.left, r.top, r.right-r.left, r.bottom-r.top, SWP_NOZORDER | SWP_NOACTIVATE);
            } else layout(true);
        }
        return 0;
    case WM_GETMINMAXINFO:
        if (!body && !GetParent(hwnd)) {
            auto& info = *reinterpret_cast<MINMAXINFO*>(lp);
            info.ptMinTrackSize.x = px(356);
            info.ptMinTrackSize.y = px(436);
        }
        return 0;
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: paint(hwnd, body); return 0;
    case WM_DRAWITEM: {
        try { draw(*reinterpret_cast<DRAWITEMSTRUCT*>(lp)); } catch (...) {}
        return TRUE;
    }
    case WM_CTLCOLORSTATIC: {
        const auto dc = reinterpret_cast<HDC>(wp);
        const auto target = reinterpret_cast<HWND>(lp);
        COLORREF color = TextColor;
        if (target == title_ || target == nxStatus_) {
            SetTextColor(dc, Surface); SetBkColor(dc, Navy);
            static HBRUSH navyBrush = CreateSolidBrush(Navy);
            return reinterpret_cast<LRESULT>(navyBrush);
        }
        if (target == draftStatus_) color = RGB(131, 72, 12);
        if (body) for (const auto& i : items_) if (i.control == target) {
            if (i.style == Style::Muted) color = MutedColor;
            if (i.style == Style::Heading) color = Navy;
            if (i.style == Style::Danger) color = Red;
            break;
        }
        SetTextColor(dc, color);
        SetBkColor(dc, body ? Background : Surface);
        return reinterpret_cast<LRESULT>(body ? background_ : paper_);
    }
    case WM_COMMAND:
        if (lp) {
            try { invoke(reinterpret_cast<HWND>(lp), HIWORD(wp)); }
            catch (...) { show(L"操作失败。检查本地目录权限与日志。"); AppendLog(L"工作台命令执行失败"); }
            return 0;
        }
        break;
    case WM_MOUSEWHEEL: scrollTo(scroll_ - GET_WHEEL_DELTA_WPARAM(wp) * 55 / WHEEL_DELTA); return 0;
    case WM_VSCROLL:
        if (body) {
            switch (LOWORD(wp)) {
            case SB_LINEUP: scrollTo(scroll_-22); break;
            case SB_LINEDOWN: scrollTo(scroll_+22); break;
            case SB_PAGEUP: scrollTo(scroll_-200); break;
            case SB_PAGEDOWN: scrollTo(scroll_+200); break;
            case SB_THUMBTRACK: { SCROLLINFO info{sizeof(info), SIF_TRACKPOS}; GetScrollInfo(hwnd, SB_VERT, &info); scrollTo(info.nTrackPos); break; }
            case SB_TOP: scrollTo(0); break;
            case SB_BOTTOM: scrollTo(y_); break;
            }
        }
        return 0;
    case WM_DESTROY:
        if (!body) {
            items_.clear();
            if (font_) DeleteObject(font_);
            if (heading_) DeleteObject(heading_);
            if (paper_) DeleteObject(paper_);
            if (background_) DeleteObject(background_);
            font_ = heading_ = nullptr; paper_ = background_ = nullptr;
            if (!(GetWindowLongPtrW(hwnd, GWL_STYLE) & WS_CHILD)) PostQuitMessage(0);
        }
        return 0;
    case WM_NCDESTROY:
        if (!body) { window_ = nullptr; body_ = nullptr; }
        break;
    }
    return DefWindowProcW(hwnd, message, wp, lp);
}
void Panel::paint(HWND hwnd, bool body) {
    PAINTSTRUCT state{};
    HDC dc = BeginPaint(hwnd, &state);
    RECT rect{};
    GetClientRect(hwnd, &rect);
    FillRect(dc, &rect, body ? background_ : paper_);
    if (!body) {
        rect.bottom = px(54);
        Fill(dc, rect, Navy);
    }
    EndPaint(hwnd, &state);
}
void Panel::draw(const DRAWITEMSTRUCT& item) {
    COLORREF fill = Surface, ink = TextColor, border = Border;
    const bool disabled = (item.itemState & ODS_DISABLED) != 0;
    UINT flags = DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX;
    if (item.hwndItem == footer_[3]) { fill = Blue; ink = Surface; border = Blue; }
    if (item.hwndItem == help_ || item.hwndItem == hideButton_) {
        fill = RGB(37,83,121); ink = Surface; border = RGB(69,112,149);
    }
    for(int i=0;i<2;++i) if(item.hwndItem==providers_[i] && ((provider_==L"MOSHENG")==(i==0))) {fill=Blue;ink=Surface;border=Blue;}
    int tabIndex = -1;
    for (int i = 0; i < StageCount; ++i) if (item.hwndItem == stages_[i]) {
        tabIndex = i;
        if (i == workflow_.stage) { fill = Blue; ink = Surface; border = Blue; }
        else if (workflow_.statuses[i] == Status::Completed) { fill = RGB(228,244,234); ink = Green; }
        else if (workflow_.statuses[i] == Status::NeedsReview || workflow_.statuses[i] == Status::Blocked) {
            fill = RGB(255,242,224); ink = RGB(131,72,12);
        }
        flags = DT_CENTER | DT_WORDBREAK | DT_NOPREFIX;
        break;
    }
    for (const auto& c : items_) if (item.hwndItem == c.control) {
        if (c.style == Style::Primary) { fill = Blue; ink = Surface; border = Blue; }
        if (c.style == Style::Selected || c.style == Style::Checked) { fill = Pale; ink = Navy; border = Blue; }
        if (c.style == Style::Check || c.style == Style::Checked)
            flags = DT_LEFT | DT_SINGLELINE | DT_VCENTER | DT_END_ELLIPSIS | DT_NOPREFIX;
        break;
    }
    if (disabled) { fill = Background; ink = RGB(120,136,151); border = Border; }
    if (item.itemState & ODS_SELECTED) border = Navy;
    Fill(item.hDC, item.rcItem, border);
    RECT content = item.rcItem;
    InflateRect(&content, -1, -1);
    Fill(item.hDC, content, fill);
    InflateRect(&content, -px(4), -px(2));
    const auto before = SelectObject(item.hDC, font_);
    SetBkMode(item.hDC, TRANSPARENT);
    SetTextColor(item.hDC, ink);
    wchar_t title[512]{};
    GetWindowTextW(item.hwndItem, title, 512);
    if (tabIndex < 0) DrawTextW(item.hDC, title, -1, &content, flags);
    else {
        const int center = (content.left+content.right)/2;
        const int diam = px(17), top = content.top + px(2);
        const auto circle = CreateSolidBrush(tabIndex==workflow_.stage ? RGB(82,151,212) : RGB(215,229,241));
        const auto previousBrush = SelectObject(item.hDC,circle);
        const auto previousPen = SelectObject(item.hDC,GetStockObject(NULL_PEN));
        Ellipse(item.hDC,center-diam/2,top,center+diam/2+1,top+diam);
        SelectObject(item.hDC,previousPen);
        SelectObject(item.hDC,previousBrush);
        DeleteObject(circle);
        RECT badge{center-diam/2,top,center+diam/2+1,top+diam};
        const auto number = std::to_wstring(tabIndex+1);
        DrawTextW(item.hDC,number.c_str(),-1,&badge,DT_SINGLELINE | DT_CENTER | DT_VCENTER);
        RECT label{content.left-px(2),top+diam+px(2),content.right+px(2),content.bottom+px(2)};
        DrawTextW(item.hDC,ShortTitles[tabIndex],-1,&label,DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS);
    }
    if (item.itemState & ODS_FOCUS) DrawFocusRect(item.hDC, &content);
    SelectObject(item.hDC, before);
}
void Panel::show(std::wstring text) {
    banner_ = std::move(text);
    if (footerStatus_) SetWindowTextW(footerStatus_, banner_.c_str());
}
bool Panel::confirm(const std::wstring& text) const {
    return MessageBoxW(window_, text.c_str(), L"XCtool · 确认", MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) == IDYES;
}
HWND Panel::add(const std::wstring& title, Style style, int x, int y, int w, int h, Action action) {
    const bool button = style == Style::Button || style == Style::Primary || style == Style::Selected ||
                        style == Style::Check || style == Style::Checked;
    auto control = Control(body_, button ? L"BUTTON" : L"STATIC", title.c_str(),
                           button ? BS_OWNERDRAW | WS_TABSTOP : SS_LEFT | SS_NOPREFIX | ((live_ && h>26) ? 0 : SS_ENDELLIPSIS));
    SendMessageW(control, WM_SETFONT, reinterpret_cast<WPARAM>(style == Style::Heading ? heading_ : font_), FALSE);
    items_.push_back({control,x,y,w,h,style,std::move(action)});
    return control;
}
void Panel::section(const std::wstring& text) {
    y_ += 9;
    add(text, Style::Heading, 12, y_, width_-42, 24);
    y_ += 27;
}
void Panel::line(const std::wstring& text, Style style, int height) {
    add(text, style, 12, y_, width_-44, height);
    y_ += height;
}
void Panel::actions(std::initializer_list<std::pair<const wchar_t*, Action>> choices) {
    const int count = static_cast<int>(choices.size());
    const int width = (width_ - 42 - (count-1)*5) / count;
    int x = 12;
    for (const auto& item : choices) {
        add(item.first, Style::Button, x, y_, width, 26, item.second);
        x += width + 5;
    }
    y_ += 31;
}
void Panel::list(const std::vector<std::wstring>& labels, int selection, int rows,
                 std::function<void(int)> onSelect) {
    HWND box = Control(body_, L"LISTBOX", L"", WS_TABSTOP | WS_BORDER | WS_VSCROLL | LBS_NOTIFY | LBS_NOINTEGRALHEIGHT);
    SendMessageW(box, WM_SETFONT, reinterpret_cast<WPARAM>(font_), 0);
    SendMessageW(box, LB_SETITEMHEIGHT, 0, px(22));
    for (const auto& text : labels) SendMessageW(box, LB_ADDSTRING, 0, reinterpret_cast<LPARAM>(text.c_str()));
    if (selection >= 0) SendMessageW(box, LB_SETCURSEL, selection, 0);
    else SendMessageW(box, LB_SETTOPINDEX, 0, 0);
    items_.push_back({box,12,y_,width_-42,rows*22+3,Style::ListBox,[box, onSelect] {
        const auto index = SendMessageW(box, LB_GETCURSEL, 0, 0);
        if (index >= 0) onSelect(static_cast<int>(index));
    }});
    y_ += rows * 22 + 8;
}
void Panel::scrollTo(int value) {
    if (!body_) return;
    RECT r{};
    GetClientRect(body_, &r);
    const int page = std::max(1, logical(r.bottom));
    scroll_ = std::clamp(value, 0, std::max(0, y_ - page));
    SCROLLINFO info{sizeof(info), SIF_RANGE | SIF_PAGE | SIF_POS, 0, std::max(0,y_-1), static_cast<UINT>(page), scroll_};
    SetScrollInfo(body_, SB_VERT, &info, TRUE);
    for (const auto& item : items_) MoveWindow(item.control, px(item.x), px(item.y-scroll_),
             px(std::max(1,item.width)), px(item.height), TRUE);
    RedrawWindow(body_, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
}
void Panel::rebuild(bool reset) {
    if (!body_ || width_ < 90) return;
    for (auto& item : items_) DestroyWindow(item.control);
    items_.clear();
    y_ = 3;
    section(StageTitles[workflow_.stage]);
    if (live_) {
        buildLive(); y_+=8; scrollTo(reset?0:scroll_); refreshShell(); return;
    }
    switch (workflow_.stage) {
    case 0: buildPrepare(); break;
    case 1: buildFeatures(); break;
    case 2: buildOperations(); break;
    case 3: buildSimulation(); break;
    case 4: buildExport(); break;
    }
    buildChecks();
    y_ += 8;
    scrollTo(reset ? 0 : scroll_);
    refreshShell();
}
void Panel::invoke(HWND source, WORD event) {
    if (busy_) return;
    if (live_ && event==BN_CLICKED) {
        for(int i=0;i<2;++i) if(source==providers_[i]) {changeProvider(i);return;}
        if(source==footer_[2]) {liveCommand(L"v4.refresh");return;}
        if (source==help_) {
            liveCommand(L"v4.help");
            return;
        }
        for(int i=0;i<StageCount;++i) if(source==stages_[i]) {livePage(i);return;}
        if(source==footer_[0]) {livePage(workflow_.stage-1);return;}
        if(source==footer_[3]) {livePage(workflow_.stage+1);return;}
        if(source==footer_[1]) {liveCommand(L"v4.save");return;}
    }
    if (event == BN_CLICKED) {
        if (source == help_) {
            MessageBoxW(window_, L"五阶段工作台使用演示数据。\n完成当前检查清单后进入下一阶段。\nNX 连接信息为只读，真实 CAM、Agent 和生产发布待接入。",
                        L"XCtool · 帮助", MB_OK | MB_ICONINFORMATION);
            return;
        }
        if (source == hideButton_) { if (hide_) hide_(); return; }
        for (int i = 0; i < StageCount; ++i) if (source == stages_[i]) {
            workflow_.visit(i); banner_.clear(); rebuild(true); return;
        }
        if (source == footer_[0]) { workflow_.visit(workflow_.stage-1); banner_.clear(); rebuild(true); return; }
        if (source == footer_[1]) { show(SaveDraft(workflow_) ? L"已保存演示草稿。" : L"保存草稿失败。"); refreshShell(); return; }
        if (source == footer_[2]) {
            const auto reason = workflow_.blocker();
            show(reason.empty() ? L"演示检查齐全，可继续。" : reason);
            return;
        }
        if (source == footer_[3]) {
            std::wstring reason;
            const int stage = workflow_.stage;
            const bool ok = workflow_.advance(reason);
            show(ok ? (stage == 4 ? L"演示已完成，生产资料待审核。" : L"已完成上一阶段的演示检查。") : reason);
            rebuild(ok);
            return;
        }
    }
    for (auto& item : items_) if (source == item.control && item.action &&
           (item.style == Style::ListBox ? event == LBN_SELCHANGE : event == BN_CLICKED)) {
        const auto action = item.action;
        action();
        return;
    }
}
void Panel::buildChecks() {
    section(L"阶段检查清单");
    auto& checks = workflow_.checks[workflow_.stage];
    for (size_t i = 0; i < checks.size(); ++i) {
        const auto& c = checks[i];
        add((c.confirmed ? L"☑  " : L"☐  ") + c.label,
            c.confirmed ? Style::Checked : Style::Check, 12, y_, width_-42, 25, [this, i] {
            auto& check = workflow_.checks[workflow_.stage][i];
            workflow_.setCheck(i, !check.confirmed);
            rebuild();
        });
        y_ += 28;
    }
    actions({{assistant_ ? L"收起 AI 助手 / 日志" : L"AI 助手 / 日志", [this] { assistant_ = !assistant_; rebuild(); }}});
    if (assistant_) {
        line(L"AI 助手待接入 · 工艺建议由人工确认。", Style::Muted);
        if (workflow_.events.empty()) line(L"暂无操作记录。", Style::Muted);
        for (auto i = workflow_.events.rbegin(); i != workflow_.events.rend() && i != workflow_.events.rbegin()+std::min<size_t>(5,workflow_.events.size()); ++i)
            line(*i, Style::Muted, 26);
    }
}
}
