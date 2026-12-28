param(
    [string]$NxRoot = $env:UGII_BASE_DIR,
    [string]$ToolchainSetup,
    [switch]$PreviewOnly,
    [switch]$RunTests
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$build = Join-Path $root 'build'
$dist = Join-Path $root 'dist/v0523'
[void](New-Item -Force -ItemType Directory -Path $build,$dist)
if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    if (-not $ToolchainSetup) {
        $ToolchainSetup = Join-Path $env:LOCALAPPDATA 'XCtoolBuildDependencies/msvc/setup_x64.bat'
    }
    if (-not (Test-Path -LiteralPath $ToolchainSetup -PathType Leaf)) {
        throw 'Start the x64 Visual Studio Developer PowerShell or pass -ToolchainSetup (x64).'
    }
    $setup = (Resolve-Path -LiteralPath $ToolchainSetup).Path
    $helper = Join-Path $build 'read_toolchain.bat'
    [IO.File]::WriteAllLines($helper, @('@echo off',('call "' + $setup + '"'), 'if errorlevel 1 exit /b 1', 'set'), [Text.Encoding]::Default)
    $variables = & $env:ComSpec /d /c $helper
    if ($LASTEXITCODE) { throw 'Toolchain setup failed' }
    foreach ($line in $variables) {
        if ($line -match '^(PATH|INCLUDE|LIB|LIBPATH)=(.*)$') {
            [Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process')
        }
    }
}
$paths = @('Workflow.cpp','ProjectStore.cpp','Dialogs.cpp','Panel.cpp','Pages.cpp','LivePanel.cpp')
$common = @('/nologo','/std:c++17','/utf-8','/EHsc','/MT','/W4','/O2','/DUNICODE','/D_UNICODE','/DWINVER=0x0A00','/D_WIN32_WINNT=0x0A00','/DNOMINMAX')
$objects = @()
function Invoke-Compiler([string[]]$Arguments) {
    & cl.exe @Arguments
    if ($LASTEXITCODE) { throw "Compiler exited with $LASTEXITCODE" }
}
Push-Location -LiteralPath $build
try {
    foreach ($name in $paths) {
        $object = Join-Path $build ([IO.Path]::ChangeExtension($name,'.obj'))
        Invoke-Compiler ($common + @('/c', (Join-Path $root ('src/' + $name)), ('/Fo' + $object)))
        $objects += $object
    }
    $uiLibs = @('user32.lib','gdi32.lib','comctl32.lib','comdlg32.lib','shell32.lib')
    Invoke-Compiler ($common + @((Join-Path $root 'src/Preview.cpp')) + $objects +
        @('/link','/SUBSYSTEM:WINDOWS',('/OUT:' + (Join-Path $dist 'XCtoolPreview.exe'))) + $uiLibs)
    if (-not $PreviewOnly) {
        if (-not $NxRoot) { $NxRoot = 'D:\Program Files\Siemens\NX2412' }
        $nxOpen = Join-Path $NxRoot 'UGOPEN'
        if (-not (Test-Path -LiteralPath (Join-Path $nxOpen 'NXOpen/ResourceBarManager.hxx') -PathType Leaf)) {
            throw "NX Open C++ SDK missing under $nxOpen. Standalone preview was built."
        }
        Invoke-Compiler ($common + @('/LD',('/I' + $nxOpen),(Join-Path $root 'src/NxPluginHost.cpp')) +
            $objects + @('/link',('/OUT:' + (Join-Path $dist 'XCtoolWorkbench.dll')),('/LIBPATH:' + $nxOpen),
            'libnxopencpp.lib','libnxopenuicpp.lib','libufun.lib','version.lib') + $uiLibs)
    }
    # Mirror make_manifest.payload so a clean build includes every planner and policy.
    $moduleRoot = Join-Path $root 'src'
    foreach ($module in (Get-ChildItem -LiteralPath $moduleRoot -File)) {
        if ($module.Extension -in '.py','.json') {
            Copy-Item -LiteralPath $module.FullName -Destination $dist -Force
        }
    }
    if ($RunTests) {
        Invoke-Compiler ($common + @((Join-Path $root 'tests/WorkflowTests.cpp'),('/I' + (Join-Path $root 'src')),
            (Join-Path $build 'Workflow.obj'),(Join-Path $build 'ProjectStore.obj'),
            '/link','/OUT:XCtoolWorkflowTests.exe','user32.lib'))
        & (Join-Path $build 'XCtoolWorkflowTests.exe')
        if ($LASTEXITCODE) { throw "Workflow tests exited with $LASTEXITCODE" }
        Invoke-Compiler ($common + @((Join-Path $root 'tests/PanelTests.cpp'),('/I' + (Join-Path $root 'src'))) +
            $objects + @('/link','/OUT:XCtoolPanelTests.exe') + $uiLibs)
        & (Join-Path $build 'XCtoolPanelTests.exe')
        if ($LASTEXITCODE) { throw "Panel tests exited with $LASTEXITCODE" }
    }
} finally {
    Pop-Location
}
Get-ChildItem -LiteralPath $dist -File -Filter 'XCtool*' | Select-Object Name,Length
