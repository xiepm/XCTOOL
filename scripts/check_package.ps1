[CmdletBinding()]
param([switch]$SourceOnly)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'package_hash.ps1')
$root = Split-Path -Parent $PSScriptRoot
$manifest = Join-Path $root 'payload.sha256'
if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) {
    throw '缺少 payload.sha256。请完整解压 XCTOOL 的 ZIP 文件。'
}
if (!$SourceOnly -and (Test-Path -LiteralPath (Join-Path $root 'installation.json'))) {
    $python = Join-Path $root 'runtime\python\python.exe'
    $receipt = Get-Content -LiteralPath (Join-Path $root 'installation.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ((Get-XcPackageHash $manifest) -ne $receipt.Manifest) {
        throw '安装清单已改变。请用完整安装包在新目录重新安装。'
    }
    Write-Host "校验已安装的 XCTOOL 和离线环境  $root"
    & $python -X utf8 (Join-Path $root 'scripts\check_runtime.py')
    if ($LASTEXITCODE) { throw '已安装文件或运行环境未通过检查，请查看上面的文件名。' }
    Write-Host '自检通过。可打开 docs\RESOURCES.html 查看配套资源。' -ForegroundColor Green
    return
}
Write-Host "正在逐项校验离线安装包  $root"
$seen = @{}
$prefix = [IO.Path]::GetFullPath($root).TrimEnd('\') + '\'
foreach ($line in (Get-Content -LiteralPath $manifest -Encoding UTF8)) {
    if ($line -notmatch '^([0-9a-f]{64})  ([^:]+)$') { throw "无效的清单记录  $line" }
    $expected = $Matches[1]
    $name = $Matches[2]
    $file = [IO.Path]::GetFullPath((Join-Path $root $name))
    if (!$file.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -or $seen.ContainsKey($name)) {
        throw "安装清单包含重复或越界路径  $name"
    }
    if (![IO.File]::Exists($file)) { throw "缺少文件或解压路径过长  $name。请在短路径完整解压 ZIP。" }
    if ((Get-XcPackageHash $file) -ne $expected) {
        throw "文件校验不符  $name。请重新下载并完整解压。"
    }
    $seen[$name] = $true
}
foreach ($item in 'Install.cmd','Uninstall.cmd','Check.cmd','scripts/install.ps1','scripts/check_package.ps1',
    'scripts/install_runtime.py','scripts/register.ps1','scripts/check_runtime.py','scripts/resource_catalog.py',
    'schemas/xc_fixture_replay.schema.json','src/XCToolAuto.py','bin/XCtoolWorkbench.dll','docs/RESOURCES.html','docs/XCTOOL_GUIDE.html',
    'runtime/xc/cam_tool_catalog.py','runtime/xc/template_catalog.py','runtime/xc/template_assistant.py',
    'runtime/xc/xc_command_ui.py','runtime/xc/Application/dlxs/XCCommandBrowser.dlx',
    'runtime/xc/reports/xc534_native_templates.json','reproductions/win64/embed.zip') {
    if (!$seen.ContainsKey($item)) { throw "清单不完整，缺少  $item" }
}
if (@($seen.Keys -like 'reproductions/win64/*.whl').Count -ne 11) { throw '离线运行环境不完整。' }
Write-Host "PASS  共 $($seen.Count) 个安装文件，SHA-256 全部一致。安装时将继续检查刀库和工艺表。" -ForegroundColor Green
