#include "Workflow.hpp"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fstream>
#include <stdexcept>
#include <type_traits>

namespace xc {
namespace {
struct Writer {
    std::ostream& out;
    void item(int value) { out.write(reinterpret_cast<const char*>(&value), sizeof value); }
    void item(const std::wstring& text) {
        item(static_cast<int>(text.size()));
        out.write(reinterpret_cast<const char*>(text.data()), text.size() * sizeof(wchar_t));
    }
    template<class Function> void sequence(size_t count, Function write) {
        item(static_cast<int>(count));
        for (size_t i = 0; i < count; ++i) write(i);
    }
};
struct Reader {
    std::istream& in;
    int number(int minimum, int maximum) {
        int value{};
        in.read(reinterpret_cast<char*>(&value), sizeof value);
        if (!in || value < minimum || value > maximum) throw std::runtime_error("invalid draft value");
        return value;
    }
    std::wstring text() {
        const int count = number(0, 32768);
        std::wstring result(static_cast<size_t>(count), L'\0');
        in.read(reinterpret_cast<char*>(result.data()), result.size() * sizeof(wchar_t));
        if (!in) throw std::runtime_error("truncated draft text");
        return result;
    }
    bool flag() { return number(0, 1) != 0; }
};
constexpr int StoreVersion = 1;
std::filesystem::path DraftPath() { return DataDirectory() / L"DEMO_workflow.draft"; }
}

bool SaveDraft(Workflow& w) {
    const auto path = DraftPath();
    auto pending = path;
    pending += L"." + std::to_wstring(GetCurrentProcessId()) + L".tmp";
    std::ofstream file(pending, std::ios::binary | std::ios::trunc);
    Writer x{file};
    x.item(StoreVersion); x.item(w.stage); x.item(w.furthest); x.item(w.revision);
    x.item(w.demoValidated); x.item(w.manifestRevision);
    x.item(w.inputManifest); x.item(w.generatedAt);
    const auto saved = Now();
    x.item(saved);
    for (int i = 0; i < StageCount; ++i) {
        x.item(static_cast<int>(w.statuses[i]));
        for (const auto& check : w.checks[i]) x.item(check.confirmed);
    }
    for (const auto& group : w.preparation) for (const auto& field : group.fields) x.item(field.value);
    for (const auto& f : w.features) {
        x.item(f.source); x.item(f.templateName); x.item(f.chain); x.item(f.tool);
        x.item(f.basis); x.item(f.missing); x.item(f.reviewed);
    }
    x.sequence(w.operations.size(), [&](size_t i) {
        const auto& op = w.operations[i];
        x.item(op.id); x.item(op.setup); x.item(op.dirty);
        for (const auto& field : op.fields) x.item(field.value);
        for (const auto& field : op.defaults) x.item(field.value);
    });
    for (const auto& issue : w.issues) x.item(issue.handled);
    x.sequence(w.repairs.size(), [&](size_t i) {
        const auto& h = w.repairs[i];
        x.item(h.at); x.item(h.target); x.item(h.before); x.item(h.after); x.item(h.reason);
    });
    for (const auto& artifact : w.artifacts) x.item(artifact.selected);
    for (const auto& field : w.simulation) x.item(field.value);
    file.close();
    if (!file || !MoveFileExW(pending.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(pending.c_str());
        return false;
    }
    w.savedAt = saved;
    w.dirty = false;
    w.log(L"演示草稿已保存");
    return true;
}

bool LoadDraft(Workflow& w) {
    std::ifstream file(DraftPath(), std::ios::binary);
    if (!file) return false;
    try {
        Reader x{file};
        x.number(StoreVersion, StoreVersion);
        Workflow draft;
        draft.stage = x.number(0, StageCount - 1);
        draft.furthest = x.number(draft.stage, StageCount - 1);
        draft.revision = x.number(1, 10000000);
        draft.demoValidated = x.flag();
        draft.manifestRevision = x.number(0, draft.revision);
        draft.inputManifest = x.text();
        draft.generatedAt = x.text();
        draft.savedAt = x.text();
        for (int i = 0; i < StageCount; ++i) {
            draft.statuses[i] = static_cast<Status>(x.number(0, static_cast<int>(Status::Completed)));
            for (auto& check : draft.checks[i]) check.confirmed = x.flag();
        }
        for (auto& group : draft.preparation) for (auto& field : group.fields) field.value = x.text();
        for (auto& f : draft.features) {
            f.source = x.text(); f.templateName = x.text(); f.chain = x.text(); f.tool = x.text();
            f.basis = x.text(); f.missing = x.text(); f.reviewed = x.flag();
        }
        const int opCount = x.number(0, 250);
        draft.operations.clear();
        for (int i = 0; i < opCount; ++i) {
            auto item = DemoOperation(0);
            item.id = x.text(); item.setup = x.text(); item.dirty = x.flag();
            for (auto& field : item.fields) field.value = x.text();
            for (auto& field : item.defaults) field.value = x.text();
            draft.operations.push_back(std::move(item));
        }
        for (auto& issue : draft.issues) issue.handled = x.flag();
        const int repairCount = x.number(0, 500);
        for (int i = 0; i < repairCount; ++i)
            draft.repairs.push_back({x.text(), x.text(), x.text(), x.text(), x.text()});
        for (auto& artifact : draft.artifacts) artifact.selected = x.flag();
        for (auto& field : draft.simulation) field.value = x.text();
        if (draft.manifestRevision && !std::filesystem::is_regular_file(draft.inputManifest)) {
            draft.manifestRevision = 0;
            if (draft.furthest == 4) draft.statuses[4] = Status::NeedsReview;
        }
        if (file.peek() != EOF) throw std::runtime_error("unexpected draft bytes");
        w = std::move(draft);
        w.log(L"已读取本地演示草稿");
        return true;
    } catch (...) {
        AppendLog(L"演示草稿格式不完整或不兼容，已保留源文件");
        return false;
    }
}
}
