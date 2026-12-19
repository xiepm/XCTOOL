#pragma once
#include "Workflow.hpp"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

namespace xc {
bool EditFields(HINSTANCE module, HWND owner, const std::wstring& title, std::vector<Field>& fields);
std::wstring SelectFile(HWND owner, const wchar_t* filter);
}
