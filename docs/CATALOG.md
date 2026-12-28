# XCTOOL 配套刀库与工艺表

由工作台实际读取的文件生成。按内容去重，同名不同内容的资源分行列出。首次使用请[下载和安装完整包](../README.md)，无需逐个下载下表文件。

解压后打开 `docs/RESOURCES.html` 可离线搜索本表、工序模板、刀柄、补充规则及示例。各表的工序行数表示可读取的内容，[原生刀路实测范围](../VALIDATION.md)另列。

## 刀库 · 17 份，1,972 条记录

|刀库|格式|记录数|文件来源|
|---|---|---:|---|
|**默认** XCWBV9Complex（V9复杂件刀库）|V9|199|`#F2299BBA` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/XCWB_V9_Complex.ms)|
|FBSJAutoDrillLibrary（FBSJ自动钻孔刀库）|V6|195|`#8501C29E` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/FBSJ自动钻孔刀库.ms)|
|FBSJAutoDrillLibrary1（FBSJ自动钻孔刀库_1）|V9|199|`#671A5D82` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/FBSJ自动钻孔刀库_1.ms)|
|ProductionToolLibrary（产品加工刀库）|V1|80|`#0A1CA467` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/产品加工刀库.ms) · [内置 钢料通用刀库](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/钢料通用刀库.ms) · [内置 铝件加工刀库](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/铝件加工刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/产品加工刀库.ms) · [参考 钢料通用刀库](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/钢料通用刀库.ms) · [参考 铝件加工刀库](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/铝件加工刀库.ms)|
|HoleToolDemo（孔加工示范刀库）|V6|88|`#B35F7EE4` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/孔加工示范刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/孔加工示范刀库.ms)|
|HoleToolDemo（孔加工示范刀库）|V6|90|`#D11A6ADE` · [试验](../runtime/xc/workbench/XCWB_pilotpacks/d11a6adea2d293f3cea4635e4c0ecba7310c4f3512008247fa8f9c82702ddd61/孔加工示范刀库.ms)|
|MosmAutoCamToolDemo（模圣零件自动编程示范刀库）|V6|239|`#17A86FD4` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/模圣零件自动编程示范刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/模圣零件自动编程示范刀库.ms)|
|ElectrodeToolLibrary（电极通用刀库）|V3|40|`#56B56974` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/电极通用刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/电极通用刀库.ms)|
|HighSpeedElectrodeTools（电极高速机刀库）|V3|51|`#F0F83098` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/电极高速机刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/电极高速机刀库.ms)|
|GraphiteElectrodeTools（石墨电极刀库）|V3|48|`#4E511E6A` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/石墨电极刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/石墨电极刀库.ms)|
|HighSpeedSteelMachining（钢料高速机刀库）|V1|85|`#E2D5DA24` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/钢料高速机刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/钢料高速机刀库.ms)|
|AluminumAutoDrillTools（铝-自动钻孔刀库）|V6|45|`#597DC924` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/铝-自动钻孔刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/铝-自动钻孔刀库.ms)|
|AluminumAutoDrillTools（铝-自动钻孔刀库）|V6|49|`#C3EB4451` · [试验](../runtime/xc/workbench/XCWB_pilotpacks/c3eb44516cc277ac03751d2dac773372b64590439db94ee780c937abf6520114/铝-自动钻孔刀库.ms)|
|AluminumAutoDrillTools2（铝-自动钻孔刀库-2）|V6|192|`#48F80FB3` · [专用](../runtime/xc/workbench/XCWB_dedicated/48f80fb301606ecf7896b531d8e6e303387122fe4404d025dd2de6ebbd417266/铝-自动钻孔刀库-2.ms)|
|AluminumAutoDrillTools2（铝-自动钻孔刀库-2）|V6|192|`#5F68456B` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/铝-自动钻孔刀库-2.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/铝-自动钻孔刀库-2.ms)|
|PartToolDemo（零件加工示范刀库）|V6|91|`#AACB2C33` · [试验](../runtime/xc/workbench/XCWB_pilotpacks/aacb2c33f9efebcc1deb30c3bbb8d4527bc0d69b074aeb1ab922da66196c087d/零件加工示范刀库.ms)|
|PartToolDemo（零件加工示范刀库）|V6|89|`#BBC1E28A` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/零件加工示范刀库.ms) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/ToolManagement/ToolMagazineList/零件加工示范刀库.ms)|

## 工艺表 · 40 份，1,588 个配置块，5,273 行工序

|类别|工艺表|格式|配置块|工序行|刀库要求|文件来源|
|---|---|---|---:|---:|---|---|
|外形|**默认** VacuumProfileDemo（外形加工-示范配置-吸盘）|V4|0|3|原表未指定|`#C831E09B` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/外形加工-示范配置-吸盘.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/外形加工-示范配置-吸盘.csv)|
|外形|XCWBV9ComplexVacuumProfile（XCWB-V9复杂吸盘外形）|V6|0|5|原表未指定|`#A7ABB65E` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/XCWB-V9复杂吸盘外形.csv)|
|外形|ViseProfileDemo（外形加工-示范配置-虎钳）|V4|0|3|原表未指定|`#077C87FA` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/外形加工-示范配置-虎钳.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/外形加工-示范配置-虎钳.csv)|
|外形|SteelMagneticEpoxyLayers（钢件外形-磁台AB胶-分层）|V6|0|4|原表未指定|`#B0B7AD07` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/钢件外形-磁台AB胶-分层.csv)|
|外形|SteelMagneticEpoxySemiFinish（钢件外形-磁台AB胶-精板中光）|V6|0|4|原表未指定|`#8FCBC8A0` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/钢件外形-磁台AB胶-精板中光.csv)|
|外形|SteelViseLayers（钢件虎钳-分层）|V6|0|3|原表未指定|`#3A104EF3` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/钢件虎钳-分层.csv)|
|外形|AluminumIPW（铝件-IPW）|V6|0|11|原表未指定|`#F7E3BB2E` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件-IPW.csv)|
|外形|AluminumBackProfileChamfer（铝件反面-外形倒角）|V6|0|1|原表未指定|`#1ECD70DA` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件反面-外形倒角.csv)|
|外形|AluminumVacuumEpoxyProfile（铝件外形-吸盘AB胶）|V6|0|4|原表未指定|`#DF707BBB` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形-吸盘AB胶.csv)|
|外形|AluminumVacuumEpoxyD4Corners（铝件外形-吸盘AB胶水-D4清角）|V6|0|5|原表未指定|`#B2941683` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形-吸盘AB胶水-D4清角.csv)|
|外形|AluminumVacuumEpoxySlope（铝件外形-吸盘AB胶水-斜面）|V6|0|5|原表未指定|`#A0E36812` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形-吸盘AB胶水-斜面.csv)|
|外形|AluminumProfile（铝件外形加工）|V6|0|4|原表未指定|`#81D3D52B` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形加工.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形加工.csv)|
|外形|AluminumSlopedProfile（铝件外形加工-斜面）|V6|0|5|原表未指定|`#20CD443D` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形加工-斜面.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件外形加工-斜面.csv)|
|外形|AluminumViseLayers（铝件虎钳-分层）|V6|0|3|原表未指定|`#CC20F5A1` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件虎钳-分层.csv)|
|外形|AluminumViseDynamicLayers（铝件虎钳-动态分层）|V6|0|3|原表未指定|`#687941FE` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件虎钳-动态分层.csv)|
|外形|AluminumViseRougher（铝件虎钳-粗皮刀）|V6|0|3|原表未指定|`#E18B1626` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/ShapeTempls/铝件虎钳-粗皮刀.csv)|
|框槽|**默认** XCV9ComplexVacuumFramePlus（XC增补-V9复杂吸盘框）|V6|87|240|XCWB_V9_Complex|`#84D1FF0F` · [增补](../runtime/xc/workbench/XCWB_supplements/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/XC增补-V9复杂吸盘框.csv)|
|框槽|XCWBV9VacuumFrame（XCWB-V9吸盘框）|V6|82|231|FBSJ自动钻孔刀库_1|`#B1916549` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/XCWB-V9吸盘框.csv)|
|框槽|XCWBV9ComplexVacuumFrame（XCWB-V9复杂吸盘框）|V6|82|231|XCWB_V9_Complex|`#632BFDBD` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/XCWB-V9复杂吸盘框.csv)|
|框槽|XCV9VacuumFramePlus（XC增补-V9吸盘框）|V6|87|240|FBSJ自动钻孔刀库_1|`#2C249308` · [增补](../runtime/xc/workbench/XCWB_supplements/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/XC增补-V9吸盘框.csv)|
|框槽|MosmPartDemo（模圣零件编程示范配置）|V4|33|135|MSaaa（原表占位名） · 已适配的通腰槽使用 模圣零件自动编程示范刀库|`#CA649A66` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/模圣零件编程示范配置.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/模圣零件编程示范配置.csv)|
|框槽|SteelMagneticFrame2To9（钢件编程配置-磁台2-9）|V6|82|231|FBSJ自动钻孔刀库|`#0A05DBEF` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/钢件编程配置-磁台2-9.csv)|
|框槽|SteelFrame2To9（钢件编程配置2-9）|V6|82|231|FBSJ自动钻孔刀库|`#82DD60AC` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/钢件编程配置2-9.csv)|
|框槽|AluminumVacuumFrame2To9（铝件编程配置-吸盘2-9）|V6|82|231|FBSJ自动钻孔刀库|`#1E779804` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/铝件编程配置-吸盘2-9.csv)|
|框槽|AluminumFrame2To9（铝件编程配置2-9）|V6|82|231|FBSJ自动钻孔刀库|`#711C27FF` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/铝件编程配置2-9.csv)|
|框槽|AluminumFrame9To1（铝件编程配置9-1）|V6|81|228|产品加工刀库|`#443EBD42` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/铝件编程配置9-1.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamFrame/FrameTempls/铝件编程配置9-1.csv)|
|孔加工|**默认** XCV9ComplexVacuumHolesPlus（XC增补-V9复杂吸盘孔）|V4|9|40|XCWB_V9_Complex|`#45E1F274` · [增补](../runtime/xc/workbench/XCWB_supplements/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/XC增补-V9复杂吸盘孔.csv)|
|孔加工|XCWBV9VacuumHoles（XCWB-V9吸盘孔）|V4|70|280|FBSJ自动钻孔刀库_1|`#B694AF54` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/XCWB-V9吸盘孔.csv)|
|孔加工|XCWBV9ComplexVacuumHoles（XCWB-V9复杂吸盘孔）|V4|4|10|XCWB_V9_Complex|`#F36095AF` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/XCWB-V9复杂吸盘孔.csv)|
|孔加工|XCV9VacuumHolesPlus（XC增补-V9吸盘孔）|V4|72|292|FBSJ自动钻孔刀库_1|`#5BFAE99E` · [增补](../runtime/xc/workbench/XCWB_supplements/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/XC增补-V9吸盘孔.csv)|
|孔加工|MosmHoleDemo（模圣零件-孔加工示范配置）|V3|70|310|零件加工示范刀库|`#247809AB` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/模圣零件-孔加工示范配置.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/模圣零件-孔加工示范配置.csv)|
|孔加工|SteelHoles（钢件）|V4|70|280|FBSJ自动钻孔刀库|`#375FD575` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/钢件.csv)|
|孔加工|SteelBackHoles（钢件反面）|V4|65|166|FBSJ自动钻孔刀库|`#35DDEC24` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/钢件反面.csv)|
|孔加工|SteelMagneticHoles（钢件磁台）|V4|70|280|FBSJ自动钻孔刀库|`#7E8AA450` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/钢件磁台.csv)|
|孔加工|AluminumDrillingNX12（铝-钻孔配置-NX12）|V1|49|169|铝-自动钻孔刀库|`#0E548DD6` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝-钻孔配置-NX12.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝-钻孔配置-NX12.csv)|
|孔加工|AluminumHoles（铝材）|V4|70|290|FBSJ自动钻孔刀库|`#5C4AC90C` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝材.csv)|
|孔加工|AluminumEpoxyHoles（铝材AB胶水）|V4|71|284|铝-自动钻孔刀库|`#4140AD4B` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝材AB胶水.csv) · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝材AB胶水.csv)|
|孔加工|AluminumBackHoles（铝材反面）|V3|59|146|铝-自动钻孔刀库|`#BBDA19D6` · [参考](../runtime/xc/reference/MS_NXTOOLS/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝材反面.csv)|
|孔加工|AluminumBackHoles（铝材反面）|V4|59|151|铝-自动钻孔刀库|`#DEECDC73` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝材反面.csv)|
|孔加工|AluminumVacuumHoles（铝材吸盘）|V4|70|280|FBSJ自动钻孔刀库|`#D4B8CB91` · [内置](../runtime/installed/MosmData/MsAutoCamMassed/SysSource/CamHole/HoleTempls/铝材吸盘.csv)|
