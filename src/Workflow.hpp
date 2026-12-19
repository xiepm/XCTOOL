#pragma once
#include <array>
#include <filesystem>
#include <string>
#include <vector>

namespace xc {
constexpr int StageCount = 5;
extern const std::array<const wchar_t*, StageCount> StageTitles;
extern const std::array<const wchar_t*, StageCount> ShortTitles;

enum class Status { NotStarted, InProgress, NeedsReview, Blocked, Completed };
const wchar_t* StatusText(Status status);
enum class Severity { Blocker, Warning, Info };

struct Field { std::wstring label, value; };
struct Group { std::wstring title; std::vector<Field> fields; };
struct Feature {
    std::wstring id, category, dimensions, setup, source, templateName, chain, tool, basis, missing;
    int count;
    bool reviewed = false;
};
struct Operation {
    std::wstring id, setup;
    std::vector<Field> fields;
    std::vector<Field> defaults;
    bool dirty = false;
};
struct Issue { Severity severity; std::wstring title, detail; bool handled = false; };
struct Repair { std::wstring at, target, before, after, reason; };
struct Artifact {
    std::wstring name, format;
    bool selected = false;
};
struct Check { std::wstring label; bool confirmed = false; };
struct NxContext {
    bool connected = false;
    std::wstring version, part;
    unsigned long tag = 0;
};

class Workflow {
public:
    Workflow();
    int stage = 0;
    int furthest = 0;
    int revision = 1;
    bool dirty = false;
    bool demoValidated = false;
    int manifestRevision = 0;
    std::wstring inputManifest, generatedAt, savedAt;
    std::array<Status, StageCount> statuses;
    std::array<std::vector<Check>, StageCount> checks;
    std::vector<Group> preparation;
    std::vector<Feature> features;
    std::vector<Operation> operations;
    std::vector<Issue> issues;
    std::vector<Repair> repairs;
    std::vector<Artifact> artifacts;
    std::vector<std::wstring> events;
    std::vector<Field> simulation;
    void fillDemoRequirements();
    void visit(int index);
    void changed(int fromStage, const std::wstring& event);
    void setCheck(size_t index, bool confirmed);
    bool advance(std::wstring& reason);
    std::wstring blocker() const;
    void record(const std::wstring& target, const std::wstring& before,
                const std::wstring& after, const std::wstring& reason);
    void log(const std::wstring& event);
};

std::wstring Now();
std::wstring DescribeFields(const std::vector<Field>& fields);
Operation DemoOperation(unsigned serial);
bool ValidOperations(const std::vector<Operation>& operations);
std::filesystem::path DataDirectory();
bool SaveDraft(Workflow& workflow);
bool LoadDraft(Workflow& workflow);
bool WriteManifest(Workflow& workflow, size_t singleArtifact, std::wstring& outputPath);
void AppendLog(const std::wstring& event);
}
