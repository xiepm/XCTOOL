#include "Dialogs.hpp"
#include <commdlg.h>
#include <algorithm>

namespace xc {
namespace {
constexpr int PerPage = 7;
constexpr int Previous = 310;
constexpr int Next = 311;
constexpr int EditId = 340;
struct Editor {
    const std::wstring& title;
    std::vector<Field> values;
    int page = 0;
    std::array<HWND, PerPage> labels{}, edits{};
    HWND prev = nullptr, next = nullptr;
};
std::wstring Text(HWND control) {
    std::wstring text(static_cast<size_t>(GetWindowTextLengthW(control)) + 1, L'\0');
    text.resize(static_cast<size_t>(GetWindowTextW(control, text.data(), static_cast<int>(text.size()))));
    return text;
}
void ReadPage(Editor& e) {
    const size_t first = static_cast<size_t>(e.page * PerPage);
    for (size_t i = 0; i < PerPage && first + i < e.values.size(); ++i) e.values[first + i].value = Text(e.edits[i]);
}
void ShowPage(Editor& e) {
    const size_t first = static_cast<size_t>(e.page * PerPage);
    for (size_t i = 0; i < PerPage; ++i) {
        const bool used = first + i < e.values.size();
        ShowWindow(e.labels[i], used ? SW_SHOW : SW_HIDE);
        ShowWindow(e.edits[i], used ? SW_SHOW : SW_HIDE);
        if (used) {
            SetWindowTextW(e.labels[i], e.values[first + i].label.c_str());
            SetWindowTextW(e.edits[i], e.values[first + i].value.c_str());
        }
    }
    EnableWindow(e.prev, e.page > 0);
    EnableWindow(e.next, first + PerPage < e.values.size());
}
INT_PTR CALLBACK EditorProc(HWND window, UINT message, WPARAM wParam, LPARAM lParam) {
    auto* e = reinterpret_cast<Editor*>(GetWindowLongPtrW(window, DWLP_USER));
    if (message == WM_INITDIALOG) {
        e = reinterpret_cast<Editor*>(lParam);
        SetWindowLongPtrW(window, DWLP_USER, reinterpret_cast<LONG_PTR>(e));
        SetWindowTextW(window, e->title.c_str());
        RECT client{};
        GetClientRect(window, &client);
        const auto g = [window](int n) { return MulDiv(n, GetDpiForWindow(window), 96); };
        const auto control = [&](const wchar_t* cls, const wchar_t* text, DWORD style, int id,
                                 int x, int y, int width, int height) {
            auto handle = CreateWindowExW(cls[0] == L'E' ? WS_EX_CLIENTEDGE : 0, cls, text,
                WS_CHILD | WS_VISIBLE | style, x, y, width, height, window,
                reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)), nullptr, nullptr);
            SendMessageW(handle, WM_SETFONT, reinterpret_cast<WPARAM>(GetStockObject(DEFAULT_GUI_FONT)), 0);
            return handle;
        };
        for (int row = 0; row < PerPage; ++row) {
            e->labels[row] = control(L"STATIC", L"", SS_CENTERIMAGE, 0, g(16), g(16 + row*32), g(116), g(24));
            e->edits[row] = control(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, EditId + row, g(134),
                                    g(16 + row*32), client.right - g(150), g(24));
            SendMessageW(e->edits[row], EM_SETLIMITTEXT, 1024, 0);
        }
        const int y = std::min(static_cast<int>(client.bottom) - g(40), g(242));
        e->prev = control(L"BUTTON", L"上一组", WS_TABSTOP, Previous, g(16), y, g(75), g(27));
        e->next = control(L"BUTTON", L"下一组", WS_TABSTOP, Next, g(95), y, g(75), g(27));
        control(L"BUTTON", L"确定", WS_TABSTOP | BS_DEFPUSHBUTTON, IDOK, client.right - g(165), y, g(70), g(27));
        control(L"BUTTON", L"取消", WS_TABSTOP, IDCANCEL, client.right - g(88), y, g(72), g(27));
        ShowPage(*e);
        SetFocus(e->edits[0]);
        return FALSE;
    }
    if (message == WM_COMMAND && e) {
        switch (LOWORD(wParam)) {
        case Previous:
        case Next:
            ReadPage(*e);
            e->page += LOWORD(wParam) == Next ? 1 : -1;
            ShowPage(*e);
            return TRUE;
        case IDOK:
            ReadPage(*e);
            EndDialog(window, IDOK);
            return TRUE;
        case IDCANCEL:
            EndDialog(window, IDCANCEL);
            return TRUE;
        }
    }
    if (message == WM_CLOSE) { EndDialog(window, IDCANCEL); return TRUE; }
    return FALSE;
}
}
bool EditFields(HINSTANCE module, HWND owner, const std::wstring& title, std::vector<Field>& fields) {
    if (fields.empty()) return false;
    Editor state{title, fields};
    struct alignas(DWORD) Template { DLGTEMPLATE data; WORD menu, cls, title; };
    Template dialog{{WS_POPUP | WS_CAPTION | WS_SYSMENU | DS_MODALFRAME | DS_CENTER,
                     0, 0, 0, 0, 255, 177}, 0, 0, 0};
    if (DialogBoxIndirectParamW(module, &dialog.data, owner, EditorProc,
                               reinterpret_cast<LPARAM>(&state)) != IDOK) return false;
    fields = std::move(state.values);
    return true;
}
std::wstring SelectFile(HWND owner, const wchar_t* filter) {
    wchar_t name[8192]{};
    OPENFILENAMEW dialog{sizeof(OPENFILENAMEW)};
    dialog.hwndOwner = owner;
    dialog.lpstrFilter = filter;
    dialog.lpstrFile = name;
    dialog.nMaxFile = static_cast<DWORD>(std::size(name));
    dialog.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    return GetOpenFileNameW(&dialog) ? name : L"";
}
}
