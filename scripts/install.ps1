param([string]$NxRoot,[string]$Destination,[switch]$Isolated,[switch]$Uninstall)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'package_hash.ps1')
$source=Split-Path -Parent $PSScriptRoot
if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 required' }
if (-not $Destination) {
    $Destination=Join-Path $env:LOCALAPPDATA 'XC_NX_098'
    if($Destination -notmatch '^[A-Za-z]:[\\/][A-Za-z0-9_.\\/-]{1,66}$'){
        $Destination=Join-Path $env:SystemDrive ('XC_NX_098_'+[Security.Principal.WindowsIdentity]::GetCurrent().User.Value.Split('-')[-1])
    }
}
$Destination=[IO.Path]::GetFullPath($Destination)
if($Destination -notmatch '^[A-Za-z]:\\[A-Za-z0-9_.\\-]{1,66}$'){throw 'Choose a short ASCII install directory without spaces.'}
$receipt=Join-Path $Destination 'installation.json'
if ($Uninstall) {
    if(!(Test-Path -LiteralPath $receipt)){ throw 'No XCTOOL installation record.' }
    $saved=Get-Content -LiteralPath $receipt -Encoding UTF8 -Raw | ConvertFrom-Json
    & (Join-Path $Destination 'scripts/register.ps1') -NxUserDir $saved.UserDir -Uninstall
    if($saved.OwnVariable -and [Environment]::GetEnvironmentVariable('UGII_USER_DIR','User') -eq $saved.UserDir){
        [Environment]::SetEnvironmentVariable('UGII_USER_DIR',$null,'User')
    }
    if($saved.Shortcut -and (Test-Path -LiteralPath $saved.Shortcut)){
        $link=(New-Object -ComObject WScript.Shell).CreateShortcut($saved.Shortcut)
        if($link.TargetPath -eq (Join-Path $Destination 'StartNX.cmd')){Remove-Item -LiteralPath $saved.Shortcut}
    }
    Write-Host "已移除插件入口，工程和数据保留在 $Destination"
    return
}
& (Join-Path $PSScriptRoot 'check_package.ps1') -SourceOnly
function Assert-XcNxVersion($Info,[string]$File) {
    # NX 2412.1700 reports major 2412 and minor 1700. Allow other maintenance builds.
    foreach($major in $Info.ProductMajorPart,$Info.FileMajorPart){
        if($major -gt 0 -and $major -ne 2412){
            throw "文件主版本为 $major，需要 NX 2412。请用 -NxRoot 指定正确的 NX 安装目录。文件 $File"
        }
    }
    if(!$Info.ProductMajorPart -and !$Info.FileMajorPart){
        Write-Warning "无法读取文件版本，请确认来自 NX 2412：$File"
    }
}
if(!$NxRoot) {
    $candidates=@($env:UGII_BASE_DIR,"$env:ProgramFiles\Siemens\NX2412")
    foreach($drive in [IO.DriveInfo]::GetDrives()){
        if($drive.DriveType -eq 'Fixed'){$candidates+=@("$($drive.Name)Program Files\Siemens\NX2412","$($drive.Name)Siemens\NX2412")}
    }
    foreach($v in ($candidates | Where-Object {$_ -and $_ -match '2412'})){
        $exe=Join-Path $v 'NXBIN/ugraf.exe'
        if(!(Test-Path -LiteralPath $exe -PathType Leaf)){continue}
        try { Assert-XcNxVersion ([Diagnostics.FileVersionInfo]::GetVersionInfo($exe)) $exe }
        catch { Write-Warning $_.Exception.Message; continue }
        $NxRoot=$v;break
    }
    if(!$NxRoot){
        Add-Type -AssemblyName System.Windows.Forms
        $dialog=New-Object Windows.Forms.OpenFileDialog
        $dialog.Title='请选 NX 2412 目录里的 NXBIN\ugraf.exe'
        $dialog.Filter='NX 2412|ugraf.exe'
        if($dialog.ShowDialog() -ne 'OK'){throw 'Cancelled'}
        $NxRoot=Split-Path -Parent (Split-Path -Parent $dialog.FileName)
    }
}
$NxRoot=[IO.Path]::GetFullPath($NxRoot).TrimEnd('\')
foreach($f in 'NXBIN/ugraf.exe','NXBIN/run_journal.exe','NXBIN/nxpythonldr.dll','NXBIN/libufun_cam.dll',
    'MACH/resource/template_part/metric/mill_planar.prt','MACH/resource/template_part/metric/hole_making.prt',
    'MACH/resource/library/tool/metric/tool_database.dat'){
    $file=Join-Path $NxRoot $f
    if(!(Test-Path -LiteralPath $file -PathType Leaf)){throw "请检查 NX 2412 加工模块及 NX Open 安装。找不到 NX 自带文件 $file"}
    if($f -in 'NXBIN/ugraf.exe','NXBIN/libufun_cam.dll'){
        Assert-XcNxVersion ([Diagnostics.FileVersionInfo]::GetVersionInfo($file)) $file
    }
}
Write-Host "NX 目录  $NxRoot"
Write-Host "XCTOOL   $Destination"
$payload=Join-Path $source 'payload.sha256'
$start=Join-Path $Destination 'StartNX.cmd'
$shortcut=$null
if(!$Isolated){
    $shortcut=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'NX 2412 - XCTOOL 0.9.8.lnk'
    $link=(New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
    if((Test-Path -LiteralPath $shortcut) -and $link.TargetPath -ne $start){throw "已有同名快捷方式：$shortcut"}
}
$python=Join-Path $Destination 'runtime/python/python.exe'
$old=$null
$retry='请保留原目录，排查上述问题后选一个尚不存在的短路径重试，例如 .\Install.cmd -Isolated -Destination C:\XC098Trial'
if(Test-Path -LiteralPath $Destination){
    if(!(Test-Path -LiteralPath $receipt -PathType Leaf)){throw "目录已存在但缺少安装记录，未覆盖 $Destination。$retry"}
    $old=Get-Content -LiteralPath $receipt -Encoding UTF8 -Raw | ConvertFrom-Json
    if(($old.Manifest -ne (Get-XcPackageHash $payload)) -or ([bool]$old.Isolated -ne [bool]$Isolated)){throw "版本或安装方式不同，未覆盖 $Destination。$retry"}
} else {
    $zip=Join-Path $source 'reproductions/win64/embed.zip'
    if((Get-XcPackageHash $zip) -ne '009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b'){throw 'Python archive checksum failed'}
    Write-Host '正在校验安装包和展开离线环境…'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try {
        [IO.Compression.ZipFile]::ExtractToDirectory($zip,(Split-Path -Parent $python))
        & $python -X utf8 (Join-Path $source 'scripts/install_runtime.py') $source $Destination
        if($LASTEXITCODE){throw '请重新解压完整的安装包。'}
    } catch { throw "展开离线环境失败，未注册插件。$Destination。$($_.Exception.Message) $retry" }
}
try {
    & $python -X utf8 (Join-Path $Destination 'scripts/check_runtime.py')
    if($LASTEXITCODE){throw '请核对离线依赖、刀库和模板。'}
} catch { throw "安装自检失败，未继续注册插件。$Destination。$($_.Exception.Message) $retry" }
$own=$false
$userDir=$env:UGII_USER_DIR
if($Isolated -or !$userDir){
    $userDir=Join-Path $Destination 'nxuser'
    $own=!$Isolated
} elseif($old -and $old.OwnVariable -and $old.UserDir -eq $userDir){ $own=$true }
try {
    [void][IO.Directory]::CreateDirectory($userDir)
    & (Join-Path $Destination 'scripts/register.ps1') -NxUserDir $userDir
} catch { throw "注册菜单未完成，请检查 $userDir。$($_.Exception.Message) $retry" }
$launcher=@'
@echo off
setlocal
set "UGII_USER_DIR=@USERDIR@"
set "UGII_BASE_DIR=@NXBASE@"
start "" "%UGII_BASE_DIR%\NXBIN\ugraf.exe"
'@
[IO.File]::WriteAllText($start,$launcher.Replace('@USERDIR@',$userDir).Replace('@NXBASE@',$NxRoot),[Text.Encoding]::Default)
if(!$Isolated){
    if($own){[Environment]::SetEnvironmentVariable('UGII_USER_DIR',$userDir,'User')}
    $link.TargetPath=$start
    $link.WorkingDirectory=$Destination
    $link.IconLocation="$NxRoot\NXBIN\ugraf.exe,0"
    $link.WindowStyle=7
    $link.Save()
}
@{UserDir=$userDir; OwnVariable=$own; Shortcut=$shortcut; Isolated=[bool]$Isolated; Manifest=(Get-XcPackageHash $payload)} |
    ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
Write-Host "资源目录  $Destination\docs\RESOURCES.html"
Write-Host "随时自检  $Destination\Check.cmd"
Write-Host '安装完成。重新启动 NX，打开毫米制单实体，再点 XC工作台 → XCTOOL 自动编程。' -ForegroundColor Green
