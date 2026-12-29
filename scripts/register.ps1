param([string]$NxUserDir = $env:UGII_USER_DIR,[switch]$Uninstall)
$ErrorActionPreference='Stop'
if (-not $NxUserDir -or -not (Test-Path -LiteralPath $NxUserDir -PathType Container)) { throw 'Pass -NxUserDir.' }
$root=Split-Path -Parent $PSScriptRoot
$owner='! XCTOOL Portable v0.9.8'
$command='XCWB_PORTABLE_OPEN'
$files=[ordered]@{}
$preserved=@{}
$dll=(Join-Path $root 'dist/v0523/XCtoolWorkbench.dll').Replace('\','/')
$quick=(Join-Path $root 'dist/v0523/XCToolAuto.py').Replace('\','/')
if (!$Uninstall -and (!(Test-Path -LiteralPath $dll) -or $dll -match '[^\x20-\x7e]')) {throw 'Build DLL first in an ASCII path'}
$files['startup/xcwb_portable.men']=@"
$owner
VERSION 120
EDIT UG_GATEWAY_MAIN_MENUBAR
TOP_MENU
    CASCADE_BUTTON XCWB_PORTABLE_MENU
    LABEL XCtool Workbench
END_OF_TOP_MENU
MENU XCWB_PORTABLE_MENU
    BUTTON $command
    LABEL XC工作台
    BITMAP computer
    ACTIONS $dll
    BUTTON XCWB_PORTABLE_AUTO
    LABEL XCTOOL 自动编程
    BITMAP manufacturing
    ACTIONS $quick
END_OF_MENU
"@
$base=@"
$owner
TITLE XC工作台
VERSION 170
BEGIN_GROUP XCWB_PortableLaunch
    LABEL 工作台
    BUTTON $command
    RIBBON_STYLE ALWAYS_LARGE_IMAGE
    BUTTON XCWB_PORTABLE_AUTO
    RIBBON_STYLE ALWAYS_LARGE_IMAGE
END_GROUP
BEGIN_GROUP XCWB_PortableInput
    LABEL 准备
    BUTTON UG_FILE_OPEN
    LABEL NX打开
    BUTTON UG_APP_MANUFACTURING
    LABEL 进入加工
END_GROUP
"@
foreach($app in 'NOPART','GATEWAY','MODELING','MANUFACTURING','DRAFTING') {
    $profile="application/profiles/UG_APP_$app"
    $files["$profile/xcwb_portable.rtb"]=$base
}
foreach($key in $files.Keys){
    $path=Join-Path $NxUserDir $key
    if(Test-Path -LiteralPath $path){
        $header=Get-Content -LiteralPath $path -TotalCount 1
        if(!$Uninstall -and ($header -eq $owner -or $header -match '^! XCTOOL Portable v0\.(?:6\.(?:8|9|10)|[78]\.0|9\.[01234567])$')){
            # Retain the workstation's additional buttons, labels and providers.
            # Never bring them into a clean install. Only retarget our own actions.
            $previous=[IO.File]::ReadAllText($path,[Text.Encoding]::GetEncoding(936))
            if($previous.Contains('XCWB_PORTABLE_AUTO') -and $previous.Contains($command) -and !$previous.Contains('XCTOOL_WORKBENCH_V01_OPEN')){
                $updated=$owner+$previous.Substring($header.Length).TrimEnd()
                if($key.EndsWith('.men')){
                    foreach($entry in @(@($command,$dll),@('XCWB_PORTABLE_AUTO',$quick))){
                        $pattern='(?m)(^[ \t]*BUTTON[ \t]+'+$entry[0]+'[ \t]*\r?\n(?:[ \t]+(?:LABEL|BITMAP)[^\r\n]*\r?\n)*[ \t]*ACTIONS[ \t]+)[^\r\n]+'
                        if([regex]::Matches($updated,$pattern).Count -ne 1){throw "Check local XCTOOL action in $path"}
                        $updated=[regex]::Replace($updated,$pattern,('$1'+$entry[1]))
                    }
                }
                $preserved[$key]=$updated
            } elseif($key.EndsWith('.rtb')){
                $pos=$previous.IndexOf('BEGIN_GROUP XCWB_Input')
                if($pos -gt 0 -and $previous.Contains('BEGIN_GROUP XCWB_PortableLaunch') -and !$previous.Contains('XCTOOL_WORKBENCH_V01_OPEN')){
                    $preserved[$key]=$base.Substring(0,$base.IndexOf('BEGIN_GROUP XCWB_PortableInput'))+$previous.Substring($pos).TrimEnd()
                }
            }
        }
        if(!$Uninstall -and $header -in @($owner,'! XCTOOL Portable v0.9.7') -and !$preserved.ContainsKey($key)){
            throw "Unknown local XCTOOL layout, use an isolated installation: $path"
        }
        if(($header -ne $owner) -and ($Uninstall -or $header -notin @('! XCTOOL Portable v0.6.0','! XCTOOL Portable v0.6.1','! XCTOOL Portable v0.6.2','! XCTOOL Portable v0.6.3','! XCTOOL Portable v0.6.4','! XCTOOL Portable v0.6.5','! XCTOOL Portable v0.6.6','! XCTOOL Portable v0.6.7','! XCTOOL Portable v0.6.8','! XCTOOL Portable v0.6.9','! XCTOOL Portable v0.6.10','! XCTOOL Portable v0.7.0','! XCTOOL Portable v0.8.0','! XCTOOL Portable v0.9.0','! XCTOOL Portable v0.9.1','! XCTOOL Portable v0.9.2','! XCTOOL Portable v0.9.3','! XCTOOL Portable v0.9.4','! XCTOOL Portable v0.9.5','! XCTOOL Portable v0.9.6','! XCTOOL Portable v0.9.7'))){throw "Not an XCTOOL Portable file: $path"}
    }
}
foreach($key in $files.Keys){
    $path=Join-Path $NxUserDir $key
    if($Uninstall){if(Test-Path -LiteralPath $path){Remove-Item -LiteralPath $path};continue}
    [void](New-Item -Force -ItemType Directory -Path (Split-Path -Parent $path))
    $content=if($preserved.ContainsKey($key)){$preserved[$key]}else{$files[$key]}
    [IO.File]::WriteAllText($path,$content+"`r`n",[Text.Encoding]::GetEncoding(936))
    Write-Output $path
}
