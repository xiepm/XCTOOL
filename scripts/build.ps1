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
    foreach ($module in 'WorkbenchPaths.py','WorkbenchLive.py','MosmCatalog.py','MosmPreview.py','MosmNative.py','WorkbenchActions.py','WorkbenchQuick.py','XCToolAuto.py','WorkbenchFaces.py','WorkbenchDatum.py','WorkbenchCatalogCutters.py','WorkbenchNativeDrill.py','WorkbenchCurrent.py','WorkbenchBracket.py','WorkbenchRegions.py','WorkbenchPassages.py','WorkbenchFixedReport.py','WorkbenchSetup.py','WorkbenchSemantics.py','WorkbenchVerification.py','WorkbenchMaterial.py','WorkbenchToolLibrary.py','WorkbenchLibraryBinding.py','WorkbenchXctool.py','WorkbenchAutoCam.py','WorkbenchP4.py','WorkbenchP4Batch.py','WorkbenchP4Motion.py','WorkbenchP4Probe.py','WorkbenchOriginal.py','WorkbenchP4Thread.py','WorkbenchThreadReview.py','WorkbenchThreadForm.py','WorkbenchThreadTrial.py','WorkbenchThreadRelief.py','WorkbenchThreadRaw.py','WorkbenchThreadPlain.py','WorkbenchReliefCheck.py','WorkbenchReliefFacet.py','WorkbenchThreadMesh.py','WorkbenchMeshRepair.py','WorkbenchReliefRepair.py','WorkbenchHoleReview.py','WorkbenchIslands.py','WorkbenchProcessChains.py','WorkbenchP4Profile.py','WorkbenchP4Recheck.py','WorkbenchP4Audit.py','WorkbenchPlanar.py','WorkbenchRecut.py','WorkbenchWhole.py','WorkbenchSpindle.py','WorkbenchP4Sweep.py','WorkbenchP4Tap.py','WorkbenchP4Alternate.py','WorkbenchMatch.py','WorkbenchStrategy.py','WorkbenchCsv.py','WorkbenchToolMeasures.py','WorkbenchToolAudit.py','WorkbenchCsvTools.py','WorkbenchAluminiumRows.py','WorkbenchBlindRows.py','WorkbenchCsvBlind.py','WorkbenchCsvCycles.py','WorkbenchCsvDrills.py','WorkbenchCsvReam.py','WorkbenchDrillRows.py','WorkbenchReamRows.py','WorkbenchRimRows.py','WorkbenchToolFit.py','WorkbenchTapFit.py','WorkbenchPilotPack.py','WorkbenchDedicatedPack.py','WorkbenchCsvThreadPilot.py','WorkbenchThreadPilotRows.py','WorkbenchCsvFinishRim.py','WorkbenchFinishRimRows.py','WorkbenchCsvExterior.py','WorkbenchCsvWalls.py','WorkbenchCsvChamfer.py','WorkbenchCsvAdaptive.py','WorkbenchCsvIsland.py','WorkbenchCsvNotch.py','WorkbenchCsvSlope.py','WorkbenchCsvIpw.py','WorkbenchCsvPocket.py','WorkbenchCsvSlot.py','WorkbenchCsvBores.py','WorkbenchCsvBoreMill.py','WorkbenchRimBores.py','WorkbenchFaceReview.py','WorkbenchCsvPilot.py','WorkbenchCsvFrame.py','WorkbenchCsvMilling.py','WorkbenchCsvTypes.json','WorkbenchMatchTemplates.json','WorkbenchHolePolicy.json','WorkbenchHolders.py','WorkbenchThreads.py','WorkbenchGeometry.py','WorkbenchGouge.py','WorkbenchP4Solid.py','WorkbenchPlanarCheck.py','WorkbenchPlanarFan.py','WorkbenchIpwEdges.py','WorkbenchProbeReview.py') {
        Copy-Item -LiteralPath (Join-Path $root ('src/'+$module)) -Destination $dist -Force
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
