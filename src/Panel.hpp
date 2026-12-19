#pragma once
#include "Workflow.hpp"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <functional>
#include <vector>

namespace xc {
class Panel {
public:
    using Live = std::function<std::wstring(const std::wstring&,const std::wstring&,const std::wstring&)>;
    void connect(Live call) { live_=std::move(call); }
    void liveCommand(const std::wstring& action);
    Panel(Workflow& workflow, std::function<NxContext()> readNx, std::function<void()> hide);
    ~Panel();
    static bool Register(HINSTANCE instance);
    HWND create(HINSTANCE instance, HWND parent = nullptr);
    void destroy();
    void refreshContext();
    HWND handle() const { return window_; }

private:
    using Action = std::function<void()>;
    enum class Style { Label, Muted, Heading, Button, Primary, Stage, Selected, Check, Checked, Danger, ListBox };
    struct Item { HWND control; int x, y, width, height; Style style; Action action; };
    Workflow& workflow_;
    std::function<NxContext()> readNx_;
    Action hide_;
    Live live_;
    std::vector<Field> liveRows_;
    std::wstring resultKind_, library_;
    std::wstring toolLibraryStatus_=L"当前刀库：读取中…";
    void refreshToolLibrary();
    int selected_=-1;
    bool busy_=false;
    bool more_=false;
    std::wstring provider_=L"MOSHENG";
    std::array<HWND,2> providers_{};
    HWND providerLabel_=nullptr;
    void changeProvider(int index);
    void livePage(int index);
    void buildLive();
    HINSTANCE instance_ = nullptr;
    HWND window_ = nullptr, body_ = nullptr;
    HFONT font_ = nullptr, heading_ = nullptr;
    HBRUSH paper_ = nullptr, background_ = nullptr;
    UINT dpi_ = 96;
    int width_ = 0, height_ = 0, y_ = 0, scroll_ = 0, feature_ = 0, operation_ = 0, simulationTab_ = 0;
    int selectedArtifact_ = 0;
    bool assistant_ = false;
    bool statusCheck_ = false;
    NxContext context_;
    std::vector<Item> items_;
    std::wstring banner_;
    HWND title_ = nullptr, nxStatus_ = nullptr, draftStatus_ = nullptr, footerStatus_ = nullptr;
    HWND help_ = nullptr, hideButton_ = nullptr;
    std::array<HWND, StageCount> stages_{};
    std::array<HWND, 4> footer_{};
    static LRESULT CALLBACK WindowProc(HWND, UINT, WPARAM, LPARAM);
    static LRESULT CALLBACK BodyProc(HWND, UINT, WPARAM, LPARAM);
    LRESULT message(HWND, UINT, WPARAM, LPARAM);
    void initControls();
    void fonts();
    void paint(HWND, bool);
    void draw(const DRAWITEMSTRUCT& draw);
    void layout(bool rebuild);
    void refreshShell();
    void createBody();
    void rebuild(bool resetScroll = false);
    void scrollTo(int pos);
    void invoke(HWND source, WORD notify);
    void show(std::wstring text);
    bool confirm(const std::wstring& text) const;
    void editGroup(int index);
    void editOperation();
    void moveOperation(int direction);
    void buildPrepare();
    void buildFeatures();
    void buildOperations();
    void buildSimulation();
    void buildExport();
    void buildChecks();
    void section(const std::wstring& text);
    void line(const std::wstring& text, Style style = Style::Label, int height = 23);
    void actions(std::initializer_list<std::pair<const wchar_t*, Action>> choices);
    void list(const std::vector<std::wstring>& labels, int selection, int rows,
              std::function<void(int)> onSelect);
    HWND add(const std::wstring& title, Style style, int x, int y, int w, int h, Action action = {});
    int px(int logical) const { return MulDiv(logical, dpi_, 96); }
    int logical(int pixels) const { return MulDiv(pixels, 96, dpi_); }
};
}
