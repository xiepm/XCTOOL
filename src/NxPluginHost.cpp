#include "Panel.hpp"
#include <commctrl.h>
#include <winver.h>
#include <memory>
#include <NXOpen/NXVariant.hxx>
#include <stdexcept>
#include <NXOpen/BasePart.hxx>
#include <NXOpen/Callback.hxx>
#include <NXOpen/NXException.hxx>
#include <NXOpen/PartCollection.hxx>
#include <NXOpen/ResourceBarManager.hxx>
#include <NXOpen/Session.hxx>
#undef CreateDialog
#include <NXOpen/UI.hxx>
#include <NXOpen/WindowHandle.hxx>
#include <uf.h>

namespace {
constexpr UINT_PTR SubclassId = 0x58435401;
constexpr UINT PartRefresh = WM_APP + 38;
std::wstring Decode(const char* value) {
    if (!value || !*value) return {};
    const auto length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value, -1, nullptr, 0);
    if (length < 2) return L"无法读取 NX 文本";
    std::wstring result(static_cast<size_t>(length), L'\0');
    MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value, -1, result.data(), length);
    result.pop_back();
    return result;
}
HINSTANCE Module() {
    HMODULE instance{};
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                       GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                reinterpret_cast<LPCWSTR>(&Module), &instance);
    return instance;
}
std::wstring HostVersion() {
    wchar_t exe[32768]{};
    if (!GetModuleFileNameW(nullptr,exe,32768)) return L"版本未知";
    DWORD ignored{};
    const auto size = GetFileVersionInfoSizeW(exe,&ignored);
    std::vector<BYTE> data(size);
    if (!size || !GetFileVersionInfoW(exe,0,size,data.data())) return L"版本未知";
    void* raw = nullptr;
    UINT count{};
    if (!VerQueryValueW(data.data(),L"\\",&raw,&count) || count < sizeof(VS_FIXEDFILEINFO)) return L"版本未知";
    const auto& info = *static_cast<VS_FIXEDFILEINFO*>(raw);
    return std::to_wstring(HIWORD(info.dwProductVersionMS)) + L"." +
           std::to_wstring(LOWORD(info.dwProductVersionMS));
}
class NxPluginHost {
public:
    NxPluginHost() : panel_(workflow_, [this]{return ReadContext();}, [this]{Hide();}) {
        panel_.connect([this](const auto& action,const auto& library,const auto& selected) {
            return Execute(action,library,selected);
        });
    }
    void Open() {
        if (tab_ < 0) {
            manager_ = NXOpen::UI::GetUI()->ResourceBarManager();
            parts_ = NXOpen::Session::GetSession()->Parts();
            tab_ = manager_->Create("XCtool Workbench", "computer");
            if (tab_ < 0) throw std::runtime_error("ResourceBarManager::Create failed");
            try {
                manager_->RegisterActivationCallback(tab_, NXOpen::make_callback(this,&NxPluginHost::Activate));
                changed_ = parts_->AddWorkPartChangedHandler(NXOpen::make_callback(this,&NxPluginHost::OnPartChanged));
            } catch (...) { Close(); throw; }
            xc::AppendLog(L"NX Resource Bar 已创建 · tab=" + std::to_wstring(tab_));
        }
        manager_->SetTabVisibility(tab_,true);
        manager_->ActivateTab(tab_);
    }
    void Close() noexcept {
        if (changed_ >= 0) {
            try { parts_->RemoveWorkPartChangedHandler(changed_); }
            catch (...) { xc::AppendLog(L"NX 工作部件监听清理未完成"); }
            changed_ = -1;
        }
        if (parent_) RemoveWindowSubclass(parent_,DockProc,SubclassId);
        panel_.destroy();
        parent_ = nullptr;
        if (manager_ && tab_ >= 0) {
            try { manager_->Destroy(tab_); }
            catch (...) { xc::AppendLog(L"Resource Bar Tab 清理未完成"); }
        }
        tab_ = -1;
        xc::AppendLog(L"XCtool NX 宿主已清理");
    }
private:
    xc::Workflow workflow_;
    xc::Panel panel_;
    NXOpen::ResourceBarManager* manager_ = nullptr;
    NXOpen::PartCollection* parts_ = nullptr;
    HWND parent_ = nullptr;
    int tab_ = -1;
    int changed_ = -1;
    const std::wstring version_ = HostVersion();

    std::wstring Execute(const std::wstring& action,const std::wstring& library,const std::wstring& selected) {
        auto asNx=[](const std::wstring& text) {
            int n=WideCharToMultiByte(CP_UTF8,0,text.data(),static_cast<int>(text.size()),nullptr,0,nullptr,nullptr);
            std::string data(n,'\0');
            if(n) WideCharToMultiByte(CP_UTF8,0,text.data(),static_cast<int>(text.size()),data.data(),n,nullptr,nullptr);
            return NXOpen::NXString(data,NXOpen::NXString::UTF8);
        };
        if (UF_initialize()) return L"\t未完成 · 无法初始化 NX UF。";
        struct Guard { ~Guard(){ UF_terminate(); } } guard;
        try {
            wchar_t path[32768]{};
            if(!GetModuleFileNameW(Module(),path,32768)) throw std::runtime_error("DLL path");
            auto bridge=std::filesystem::path(path).parent_path()/L"WorkbenchLive.py";
            std::vector<NXOpen::NXVariant> args;
            for(const auto& s:{action,library,selected}) args.emplace_back(NXOpen::NXVariantEntry(asNx(s)));
            auto out=NXOpen::Session::GetSession()->Execute(asNx(bridge.wstring()),NXOpen::NXString(""),NXOpen::NXString("run"),args);
            return Decode(std::get<NXOpen::NXString>(std::get<NXOpen::NXVariantEntry>(out)).GetUTF8Text());
        } catch(const NXOpen::NXException& e) {
            return L"\t未完成 · "+Decode(e.Message());
        } catch(const std::exception& e) {
            return L"\t未完成 · "+Decode(e.what());
        }
    }
    xc::NxContext ReadContext() const {
        if (!parts_) return {};
        xc::NxContext result{true,version_,{}};
        auto* work = parts_->BaseWork();
        if (work) { result.part = Decode(work->Leaf().GetUTF8Text()); result.tag=work->Tag(); }
        return result;
    }
    void Hide() {
        manager_->SetTabVisibility(tab_,false);
        xc::AppendLog(L"NX Resource Bar 已隐藏");
    }
    void OnPartChanged(NXOpen::BasePart*) {
        if (parent_) PostMessageW(parent_,PartRefresh,0,0);
    }
    void Resize() const {
        RECT rectangle{};
        if (!parent_ || !panel_.handle() || !GetClientRect(parent_,&rectangle)) return;
        SetWindowPos(panel_.handle(),nullptr,0,0,rectangle.right,rectangle.bottom,SWP_NOACTIVATE | SWP_NOZORDER);
    }
    int Activate(int id) noexcept {
        try {
            auto* wrapper = manager_->GetWindowHandle(id);
            auto parent = wrapper ? reinterpret_cast<HWND>(wrapper->GetHandle()) : nullptr;
            if (!IsWindow(parent)) throw std::runtime_error("NX docking HWND is not available");
            if (parent != parent_ || !IsWindow(panel_.handle())) {
                if (parent_) RemoveWindowSubclass(parent_,DockProc,SubclassId);
                panel_.destroy();
                parent_ = parent;
                if (!SetWindowSubclass(parent_,DockProc,SubclassId,reinterpret_cast<DWORD_PTR>(this))) {
                    parent_ = nullptr;
                    throw std::runtime_error("Could not observe docking resize");
                }
                if (!panel_.create(Module(),parent_)) throw std::runtime_error("Could not create the child panel");
                xc::AppendLog(L"NX Resource Bar child HWND 已创建");
            }
            Resize();
            panel_.refreshContext();
            xc::AppendLog(L"NX Resource Bar 已激活");
            return 0;
        } catch (const NXOpen::NXException& error) {
            xc::AppendLog(L"NX Resource Bar 激活错误 · " + Decode(error.Message()));
        } catch (...) {
            xc::AppendLog(L"NX Resource Bar 激活错误 · 无法建立子窗口");
        }
        return 1;
    }
    static LRESULT CALLBACK DockProc(HWND hwnd, UINT message, WPARAM wp, LPARAM lp, UINT_PTR, DWORD_PTR ref) {
        auto* self = reinterpret_cast<NxPluginHost*>(ref);
        if (message == WM_SIZE) self->Resize();
        if (message == PartRefresh) {
            try { self->panel_.refreshContext(); }
            catch (...) { xc::AppendLog(L"当前 NX 部件只读刷新失败"); }
            return 0;
        }
        if (message == WM_NCDESTROY) {
            RemoveWindowSubclass(hwnd,DockProc,SubclassId);
            self->parent_ = nullptr;
        }
        return DefSubclassProc(hwnd,message,wp,lp);
    }
};

std::unique_ptr<NxPluginHost> host;
}
extern "C" __declspec(dllexport) void ufusr(char*, int* code, int) {
    if (code) *code = 1;
    const int started = UF_initialize();
    if (started) { xc::AppendLog(L"NX UF 初始化错误 " + std::to_wstring(started)); return; }
    try {
        if (!host) host = std::make_unique<NxPluginHost>();
        host->Open();
        if (code) *code = 0;
    } catch (const NXOpen::NXException& error) {
        const auto detail=Decode(error.Message());
        xc::AppendLog(L"打开工作台失败 · "+detail);
        MessageBoxW(nullptr,detail.c_str(),L"XCtool 工作台",MB_OK|MB_ICONERROR);
    } catch (...) {
        xc::AppendLog(L"打开工作台失败 · 请查看日志");
        MessageBoxW(nullptr,L"工作台初始化失败，请查看日志。",L"XCtool 工作台",MB_OK|MB_ICONERROR);
    }
    UF_terminate();
}
extern "C" __declspec(dllexport) int ufusr_ask_unload() { return NXOpen::Session::LibraryUnloadOptionAtTermination; }
extern "C" __declspec(dllexport) void ufusr_cleanup() {
    if (!host) return;
    const int initialized = UF_initialize();
    host->Close();
    host.reset();
    if (!initialized) UF_terminate();
}
