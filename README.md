# XCTOOL

Siemens NX 2412 的 XC 工作台源码初版。基于 v0.5.23，包含 C++ 停靠面板、功能区注册、Python 联动、加工副本检查和一组离线测试。当前为开发预览版，所有示例均未放行上机。

## 使用流程

1. 在 NX 打开已经保存的零件，从「XC工作台」功能区打开面板。选「XCTOOL」或「模圣」作为当前功能来源。
2. 在「输入准备」核对目标体、毛坯、加工坐标系、安全平面、刀具库及装夹。选刀库后使用「确认使用」。
3. 进入「特征与工艺」，确认工艺模板及刀具匹配，打开「XCTOOL 自动编程」。符合前置条件时，可在副本上执行整件自动编程。
4. 在「工艺优化」「仿真后处理」检查工序、刀路、过切、刀柄与检查体、顺序材料去除和补加工结果。核对设计、实物、装夹与机床后，另行审核输出。
5. 在「资料输出」查看记录。遇到 REVIEW 时查看逐项证据，保留未解决的问题。

## 编译与本地运行

Windows x64 下使用 Visual Studio 2022 C++ 工具链、Windows SDK 和 NX 2412 UGOPEN。建议使用英文路径和 x64 Developer PowerShell。只看界面时可省去 NX SDK。

```powershell
./scripts/build.ps1 -PreviewOnly
./dist/v0523/XCtoolPreview.exe
```

编译正式插件并执行两个 C++ 测试。注册前确认环境变量指向自己的 NX 安装和用户目录。关闭并重新启动 NX 后加载菜单。

```powershell
./scripts/build.ps1 -NxRoot $env:UGII_BASE_DIR -RunTests
./scripts/register.ps1 -NxUserDir $env:UGII_USER_DIR
```

使用同一注册脚本加 `-Uninstall` 移除本工作台注册项。不要用本仓库覆盖已有的 NX 自定义目录。

### 环境依赖

| 内容 | 运行条件 |
|---|---|
| 面板与界面预览 | `src/*.cpp`、`src/*.hpp` 和 Windows 工具链 |
| NX 交互及批处理 | NX Open、NX CAM 许可和 run_journal。Windows 端另用 Python 3.11 x64 执行网格分析 |
| 本地工艺和刀库 | 原工程使用 `D:/XC_NXTOOLS` 下的 XC 执行模块及资源、`D:/MS_NXTOOLS` 的模圣数据及已安装的相关插件 |
| 材料去除 | 原工程 P08 的 `nx_dataset_bridge`，由 WorkbenchMaterial.py 加载。默认搜索位置包含 `D:/AICNC/projects/08_mastercam_bridge/src` |
| 现场输出 | 用户自己的机床、实刀、夹具、授权后处理和验证记录 |

仓库不分发商业插件、厂商 CAD、零件、私有刀库、生产后处理或外部执行器。独立克隆可以编译工作台和运行界面预览。完整 CAM 运行依赖上表所列的本地环境。首次迁移时核对 WorkbenchLive.py、WorkbenchXctool.py、WorkbenchHolders.py、WorkbenchMaterial.py 和 WorkbenchP4Batch.py 内的路径。

### Python 检查

```powershell
python -m pip install -r requirements-review.txt
python -X utf8 -m pytest -q (Get-ChildItem tests/*Tests.py).FullName
```

## M8×1.25 单牙铣刀对照

[Harvey Tool 882132 产品页与原厂 DXF](https://www.harveytool.com/products/tool-details-882132) 提供用于本次建模的轮廓。限定右旋、毫米、+Z、末道为单一已复核螺旋的两种样件，使用虚拟刀柄和检查板。在单独的 NX 批处理副本中重放。不会替换已有工程、输出 NC 或改变原验收结论。

- 使用厂家原文件。已验证的 SHA-256 为 `0e656d9e7dabec0c89e1f55dc08eb50e5ddd526c5721df92a8c0289241e7fee4`。
- 在原工程环境中，将该文件放到 `%LOCALAPPDATA%/XCtoolWorkbench/verification/Harvey_882132.dxf` 即启用附加复核。移出即可关闭。工作台自动复核使用当前用户目录下的 Programs/Python/Python311/python.exe，需在该解释器中安装分析依赖。
- 对已有 `review/thread_study/sources.csv` 的检查目录，也可用以下命令重放到新目录。依次传入已有任务目录、原厂 DXF 和尚不存在的输出目录。

```powershell
python -X utf8 scripts/thread_form_replay.py $job $dxf $newOutputDirectory
```

查看 `native_check.json`、`witness.csv`、`ipw/comparison.json` 和 `independent_*/summary.txt`。后者为独立重建，保留 NX 原始记录。未验证完整有效牙长、螺纹公差和实际装夹。[查看五件样件的复测范围与未解决项](VALIDATION.md)。

### 新增的检查选项

每个适用螺纹沿 24 个角度抽取 7,680 个点，分别检查下端、中段和上端。对照表在 `section_check.csv`，`boundary` 单独统计。这个网格用于发现原疑点未覆盖的区域，不能作为完整牙型检验。

- `--review-copy` 将已完成原生检查的试验刀路保存在独立的 `FORM_REVIEW_ONLY.prt`，随后重开核对刀具、工序与刀位。只有生成 `review_copy.sha256` 才代表这一步完成。该文件不构成放行证明。
- `--aligned-ends` 复核两份已单独核对终端空间的参考实体。其他设计会拒绝执行。末端的实际刀尖可能低于螺纹名义底部，所以这个策略不会在通用工作台上自动应用。
- `scripts/repair_ipw_copy.py` 在外部 Python 环境运行，参数依次为含 `final_ipw.json`、`comparison.json`、`fine.json` 的文件夹、对应的 `samples.json` 和一个新目录。仅处理局部开口、极短夹边和重合反向面。两档逐点检测全部保持一致后才写入 `review.txt`。超出支持范围时保留原网格并报错。输出 PLY 仅供诊断。
