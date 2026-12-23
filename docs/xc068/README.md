# 逐行试件索引

[operations.csv](operations.csv) 是工艺表行和试件的索引。按模板 SHA256、工序行号、行 SHA256 一起定位。同名、不同来源的工序不能互相折算。历史通过列对应 0.6.7 已有的 37 行，重建时只用它冻结选样。核对验收仍读取历史原始回执。运行范围和数字见 [验证记录](../../VALIDATION.md)。

## 在独立测试目录重建首批试件

开发机需要装有 CadQuery 的 Python、NX 2412 加工及 NX Open 许可。在仓库根目录用 PowerShell 执行。下列命令只针对新建试件。目录名称需要未使用过。将 NX 安装目录设置为本机实际路径。

```powershell
$repo = (Get-Location).Path
$out = Join-Path $env:TEMP ('xc-coupons-' + [guid]::NewGuid().ToString('N'))
$journal = Join-Path $env:UGII_BASE_DIR 'NXBIN/run_journal.exe'
python -X utf8 tests/FeatureCoupons.py docs/xc068/operations.csv "$out/coupons"
& $journal "$repo/tests/NxCouponReadback.py" -args $repo "$out/coupons" "$out/nxread" 0 1
python -X utf8 tests/CouponMatch.py "$out/coupons" "$out/nxread" "$out/match.csv"
python -X utf8 tests/CouponSuites.py $out
```

首批共 296 种几何。一个特征块可含多行，多个块可复用同一试件。部分螺纹只建了底孔，颜色、属性、装夹及倾斜方向等附加条件见 cases.json 的 geometry。试件由规则尺寸生成，缺失的孔段即使可以借同表案例构造，仍须独立复核。匹配结果不证明已加工。

## 隔离环境中的原生回归

- 在空的 NX 测试会话中调用 `NxCouponCam.py`，参数依次为仓库或隔离安装目录、nxread、任务 JSON、全新的结果目录、起始索引 0 和步长 1。tables.json 是每表一个样例，all_tables.json 是初始全集。命令会在试件会话中指定其声明的测试毛坯和基准，关闭时不保存。
- `DrillCoupons.py "$out/drillModels"` 为 157 个专用钻孔配置生成修订试件和 jobs.json。须再次用 NxCouponReadback 导入该目录。批处理使用 `IsolatedDrilling.py`，参数依次为 $out、jobs.json 路径、结果子目录名、NX 根目录、测试用自定义目录清单、起始索引和步长。每项使用单独的 NX 进程及私有刀具数据库。旧案例和修订案例须分开保留，不能用同一目录覆盖。
- `NxCatalogReadback.py` 接收仓库目录、未加工试件 PRT 和新输出目录。随后对同一刀库快照运行 `ToolMatrix.py`，参数依次为输出根目录和刀具回读目录。查看 equivalents.csv 的 result 与 both_nx_readbacks。两端均回读且唯一匹配时仍须通过目标工序检查。
- `CouponReport.py` 接收完整的回执归档根目录、首个界面报告目录（缺失时传 -）、0.6.7 历史回执目录和其余界面报告目录。要补充界面证据，需同时存放 ui 子目录内实际保存的 PRT 及 NxCouponReopen 生成的重开记录。核查失败会保留在 attempts.csv。追加别的批次前先核对目录中没有过期或混用版本的回执。
- `CouponSummary.py` 针对本次完整归档生成本地 HTML 和试件包，包含历史修订几何目录 shape06models、drillModels、最终钻孔任务 dRepro/jobs.json 与跨库检索表。完整归档的所有中间版本与原始会话并未包含在源码仓库。仅靠本索引无法重建上次的验证结果。生成的页面只在原归档所在机器上提供原生报告链接。
