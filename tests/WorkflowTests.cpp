#include "Workflow.hpp"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fstream>
#include <iostream>
#include <stdexcept>

namespace {
void Expect(bool pass, const char* reason) { if (!pass) throw std::runtime_error(reason); }
void Confirm(xc::Workflow& w) {
    for (size_t i=0; i<w.checks[w.stage].size(); ++i) w.setCheck(i,true);
}
}
int main() {
    try {
        wchar_t temp[32768]{};
        if (!GetTempPathW(32768,temp)) throw std::runtime_error("test temporary directory");
        auto root=std::filesystem::path(temp) /
            (L"XCtoolWorkflowTest-" + std::to_wstring(GetCurrentProcessId()) + L"-" + std::to_wstring(GetTickCount64()));
        SetEnvironmentVariableW(L"LOCALAPPDATA",root.c_str());
        xc::Workflow w;
        std::wstring reason;
        w.visit(4);
        Expect(w.stage==0,"closed stage visit");
        Expect(!w.advance(reason) && w.statuses[0]==xc::Status::Blocked,"missing G1 blocked");
        Confirm(w);
        Expect(!w.advance(reason),"unresolved requirements cannot be checked away");
        w.fillDemoRequirements();
        Confirm(w);
        Expect(w.advance(reason) && w.stage==1,"G1 completion");
        Confirm(w);
        Expect(!w.advance(reason),"unreviewed feature gate");
        for (auto& f:w.features) {f.reviewed=true; f.missing.clear();}
        Expect(w.advance(reason) && w.stage==2,"G2 completion");
        Confirm(w);
        Expect(!w.advance(reason),"outstanding blocker");
        w.issues[0].handled=true;
        w.operations[0].dirty=true;
        Expect(!w.advance(reason),"invalidated operation");
        w.operations[0].dirty=false;
        const auto old=w.operations[0].fields[9].value;
        w.operations[0].fields[9].value=L"-1";
        Expect(!w.advance(reason),"invalid numeric parameter");
        w.operations[0].fields[9].value=old;
        Expect(w.advance(reason) && w.stage==3,"optimization completion");
        Confirm(w);
        Expect(!w.advance(reason),"validation not executed");
        w.demoValidated=true;
        Expect(w.advance(reason) && w.stage==4,"demo validation completion");
        Confirm(w);
        Expect(!w.advance(reason),"manifest missing");
        std::wstring output;
        Expect(xc::WriteManifest(w,w.artifacts.size(),output),"manifest written");
        Expect(std::filesystem::is_regular_file(output),"manifest file present");
        std::ifstream evidence{std::filesystem::path(output)};
        const std::string body{std::istreambuf_iterator<char>(evidence),{}};
        Expect(body.find("\"production_release\": false")!=std::string::npos &&
               body.find("DEMO_METADATA_ONLY")!=std::string::npos,"export labels");
        Expect(w.advance(reason) && w.statuses[4]==xc::Status::Completed,"export review completion");
        w.repairs.push_back({xc::Now(),L"OP-10",L"360",L"420",L"测试"});
        Expect(xc::SaveDraft(w) && !w.dirty,"draft saved");
        xc::Workflow restored;
        Expect(xc::LoadDraft(restored),"draft round-trip");
        Expect(restored.statuses==w.statuses && restored.issues[0].handled &&
               restored.repairs.size()==1 && restored.inputManifest==output,"preserved gates and repairs");
        restored.changed(0,L"edit input");
        Expect(!restored.demoValidated && restored.manifestRevision==0 &&
               restored.statuses[4]==xc::Status::NeedsReview && !restored.checks[4][0].confirmed,"upstream invalidation");
        Expect(!xc::WriteManifest(restored,restored.artifacts.size(),output),"stale export blocked");
        Expect(!restored.advance(reason),"earlier gate enforced");
        std::wcout << L"PASS: stage locks, feature review, blockers, dirty operations, numerical validation, demo evidence, export, draft persistence, invalidation.\n"
                   << L"Isolated test files: " << root.wstring() << L"\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "FAIL: " << error.what() << "\n";
        return 1;
    }
}
