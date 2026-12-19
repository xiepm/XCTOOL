param([string]$NxUserDir = $env:UGII_USER_DIR,[switch]$Uninstall)
$ErrorActionPreference='Stop'
if (-not $NxUserDir -or -not (Test-Path -LiteralPath $NxUserDir -PathType Container)) { throw 'Pass -NxUserDir.' }
$root=Split-Path -Parent $PSScriptRoot
$owner='! XCtoolWorkbench v0.5.23'
$command='XCTOOL_WORKBENCH_V01_OPEN'
$files=[ordered]@{}
$dll=(Join-Path $root 'dist/v0523/XCtoolWorkbench.dll').Replace('\','/')
if (!$Uninstall -and (!(Test-Path -LiteralPath $dll) -or $dll -match '[^\x20-\x7e]')) {throw 'Build DLL first in an ASCII path'}
$files['startup/xctool_workbench_v01.men']=@"
$owner
VERSION 120
EDIT UG_GATEWAY_MAIN_MENUBAR
TOP_MENU
    CASCADE_BUTTON XCTOOL_WORKBENCH_V01_MENU
    LABEL XCtool Workbench
END_OF_TOP_MENU
MENU XCTOOL_WORKBENCH_V01_MENU
    BUTTON $command
    LABEL XC工作台
    BITMAP computer
    ACTIONS $dll
END_OF_MENU
"@
$base=@"
$owner
TITLE XC工作台
VERSION 170
BEGIN_GROUP XCWB_Launch
    LABEL 工作台
    BUTTON $command
    RIBBON_STYLE ALWAYS_LARGE_IMAGE
END_GROUP
BEGIN_GROUP XCWB_Input
    LABEL 1 模圣准备
    BUTTON MS_M_OPENPART1
    LABEL 模圣打开
    RIBBON_STYLE ALWAYS_LARGE_IMAGE
    BUTTON UG_FILE_OPEN
    LABEL NX打开
    BUTTON UG_APP_MANUFACTURING
    LABEL 进入加工
END_GROUP
"@
$prepare=@"
BEGIN_GROUP XCWB_ToolLibrary
    LABEL 模圣刀具库
    BUTTON MS_CAM_CUTTER_LIBRARY_BTN
    LABEL 刀具库
    BUTTON MS_CAM_CUTTER_SELECTOR_BTN
    LABEL 选刀
    BUTTON MS_CAM_HOLDER_LIBRARY_BTN
    LABEL 刀柄库
    BUTTON MS_CAM_TOOL_NUMBER_BTN
    LABEL 刀号管理
END_GROUP
BEGIN_GROUP XCWB_Geometry
    LABEL 部件与毛坯
    BUTTON MS_ORIENTATION_BODY_BTN
    LABEL 图形设基准
    BUTTON MS_CAM_SPECIFY_PART_BTN
    LABEL 指定部件
    BUTTON quick_cam_high_box
    LABEL 星空毛坯
    BUTTON MS_CAM_SPECIFY_BLANK_BTN
    LABEL 指定加工毛坯
    BUTTON MS_CAM_SPECIFY_CHECK_BODY_BTN
    LABEL 指定检查体
END_GROUP
"@
$match=@"
BEGIN_GROUP XCWB_Features
    LABEL 2 模圣工艺匹配
    BUTTON MS_PART_AUTO_CAM_BTN
    LABEL 模圣自动编程
    RIBBON_STYLE ALWAYS_LARGE_IMAGE
"@
$cam=@"
    BUTTON MS_CAM_FEATURE_GEOMS_BTN
    LABEL 特征几何
    BUTTON MS_CAM_OPER_TEMPLATE_BTN
    LABEL 工序模板
    BUTTON MS_CAM_CUT_PARAM_TEMPLATE_BTN
    LABEL 切削参数模板
END_GROUP
BEGIN_GROUP XCWB_Paths
    LABEL 模圣刀路
    BUTTON MS_CAM_GENERATE_SELECT_TOOL_PATH_BTN
    LABEL 生成选中刀路
    BUTTON MS_CAM_GENERATE_TOOL_PATH_BTN
    LABEL 生成全部刀路
    BUTTON MS_CUTTING_PARAME_LIBRARY_BTN
    LABEL 切削参数库
END_GROUP
BEGIN_GROUP XCWB_Review
    LABEL 3 模圣工艺优化
    BUTTON MS_CAM_SIMPLE_PARAM_BTN
    LABEL 简易参数
    BUTTON MS_CAM_EDIT_PARAMETERS_BTN
    LABEL 工序参数
    BUTTON MS_EDIT_TOOL_PATH_BTN
    LABEL 刀轨编辑
    BUTTON MS_CAM_REPLAY_PATH_BTN
    LABEL 刀轨回放
END_GROUP
BEGIN_GROUP XCWB_Post
    LABEL 4 模圣后处理
    BUTTON MS_CAM_POST_SHEET_BTN
    LABEL 后处理与程序单
    RIBBON_STYLE ALWAYS_LARGE_IMAGE
    BUTTON MS_CAM_PARAM_SHEET_TEMPLATE_BTN
    LABEL 程序单模板
END_GROUP
"@
$legacy=@"
BEGIN_GROUP XCWB_XC
    LABEL 旧版 XCTOOL
    BUTTON XCTOOL_TOOL_LIST_BTN
    BUTTON XCTOOL_CAM_OPER_TEMPLATE_BTN
    BUTTON XCTOOL_PART_AUTO_CAM_BTN
    LABEL XC自动编程
    BUTTON XCTOOL_VERIFY_BTN
END_GROUP
"@
foreach($app in 'NOPART','GATEWAY','MODELING','MANUFACTURING','DRAFTING') {
    $profile="application/profiles/UG_APP_$app"
    if($app -eq 'MANUFACTURING'){
        $ribbon=($base,$prepare,$match,$cam,$legacy) -join "`r`n"
    } else {
        $ribbon=($base,$match,'END_GROUP',$legacy) -join "`r`n"
    }
    $files["$profile/xcwb_main.rtb"]=$ribbon
}
foreach($key in $files.Keys){
    $path=Join-Path $NxUserDir $key
    if(Test-Path -LiteralPath $path){
        $header=Get-Content -LiteralPath $path -Encoding Ascii -TotalCount 1
        if($header -ne $owner -and $header -ne '! XCtoolWorkbench v0.5.22' -and $header -ne '! XCtoolWorkbench v0.5.20' -and $header -ne '! XCtoolWorkbench v0.5.21' -and $header -ne '! XCtoolWorkbench v0.5.18' -and $header -ne '! XCtoolWorkbench v0.5.16' -and $header -ne '! XCtoolWorkbench v0.5.17' -and $header -ne '! XCtoolWorkbench v0.5.15' -and $header -ne '! XCtoolWorkbench v0.5.14' -and $header -ne '! XCtoolWorkbench v0.5.13' -and $header -ne '! XCtoolWorkbench v0.5.12' -and $header -ne '! XCtoolWorkbench v0.5.11' -and $header -ne '! XCtoolWorkbench v0.5.10' -and $header -ne '! XCtoolWorkbench v0.5.9' -and $header -ne '! XCtoolWorkbench v0.5.8' -and $header -ne '! XCtoolWorkbench v0.5.7' -and $header -ne '! XCtoolWorkbench v0.5.6' -and $header -ne '! XCtoolWorkbench v0.5.5' -and $header -ne '! XCtoolWorkbench v0.5.4' -and $header -ne '! XCtoolWorkbench v0.5.3' -and $header -ne '! XCtoolWorkbench v0.5.2' -and $header -ne '! XCtoolWorkbench v0.5.1' -and $header -ne '! XCtoolWorkbench v0.5' -and $header -ne '! XCtoolWorkbench v0.4.1' -and $header -ne '! XCtoolWorkbench v0.4' -and $header -ne '! XCtoolWorkbench v0.3' -and $header -ne '! XCtoolWorkbench v0.2' -and !($key -like '*.men' -and $header -eq '! XCtoolWorkbench v0.1 user menu')){throw "Unexpected owner: $path"}
    }
}
foreach($key in $files.Keys){
    $path=Join-Path $NxUserDir $key
    if($Uninstall){if(Test-Path -LiteralPath $path){Remove-Item -LiteralPath $path};continue}
    [void](New-Item -Force -ItemType Directory -Path (Split-Path -Parent $path))
    [IO.File]::WriteAllText($path,$files[$key]+"`r`n",[Text.Encoding]::GetEncoding(936))
    Write-Output $path
}
