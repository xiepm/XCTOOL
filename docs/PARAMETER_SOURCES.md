# XCTOOL 离线切削参数核对

`src/WorkbenchProcessLimits.py` 的 `assess(record)` 只读取单道工序。离线计算不访问网络，不写入 NX 或 NC。下列链接供核对原始依据。没有真实刀具、机床、夹具和试切证据时，目录数值只能作为比较起点。输出始终保留 `production_release=false`。

## 新建工序的名义值与驱动值

R12b 对已绑定的直刃平底刀型腔铣、等高铣、指定的体积铣轮廓和 G83 深孔钻入口，限定毫米、固定 RPM、每分钟切削进给。先核对父刀具、直径、刃数、类型和钻尖角等适用字段。铣削还要核对圆弧进给补偿。再用 NX 按转速重算派生值。若 NX 保留旧模板的名义速度，只更新从属切速并回读，不反向求转速。

提交前后复查固定转速、十三项进给、单位、继承状态和原生存储参数 UF4003、4004、4005、4008、4013。持久值偏离预期则停止该次生成。钻削仍需独立核对每转进给，UF4004 仅作存储一致性检测。圆鼻刀、球刀等需结合实际切削直径另核。修正名义显示值不会缩短加工时间，也无法说明真实切削负荷合理。

## 孔铣的每齿进给

NX 存储值 UF4004 按 F ÷ 转速 ÷ 刀具刃数核对，单位为 mm/齿。该值只反映给定转速和程序进给下的名义值。根据 [Sandvik Coromant 圆弧进给说明](https://www.sandvik.coromant.com/en-gb/knowledge/milling/programming)，内圆加工时要区分刀心和孔壁进给，结合数控系统与补偿方式确定适用基准。程序不会仅按直径比例自动放大进给。核对实际参与切削的刃数、悬伸、容屑和刀具建议工况后才能评价负荷。

## 独立盲孔副本的预钻和螺旋铣

[Haas 铣削编程手册 G83](https://www.haascnc.com/content/dam/haascnc/en/service/reference/programming-workbooks/mill---programming-workbook.pdf#page=83) 将恒定啄钻量 Q 作为增量。这里区分每次啄钻量和孔总深度，分别核对 NX 设置和刀位。

[Sandvik Coromant 螺旋进刀说明](https://www.sandvik.coromant.com/en-us/knowledge/milling/milling-holes-cavities-pockets/ramping) 要求结合允许的轴向切深、刀具和进刀角核对螺距。内孔刀心轨道直径取孔径减去两倍单侧余量，再减刀径。螺旋角取每圈下降量与刀心圆周长之比的反正切。Ø12 孔、单侧余量 0.1 mm、Ø6 刀和 0.5 mm 每圈的试算得到 5.8 mm 轨道与约 1.57°。这些数值仅解释原表。现场提出的 1° 用于审查提示，仍需对应刀具型号的适用条件与试切证据。轴向步距不能直接替代每圈下降量。

## 如何读结果

- `errors` 表示数值非法、尺寸几何矛盾、目录身份冲突、超出显式设备上限或已知头数的攻丝同步错误。
- `review` 记录缺少的证据、比较差异及需现场核对的工况。参数超出厂商参考点不能直接解释为过切，仿真正常也不能据此批准实切。
- `derived` 保存有足够数据才能计算的量。`ranges` 给出字段单位、范围或限制条件。`sources` 给出原始资料。`recommendation` 为匹配的目录记录，未命中为 null。相同上下界表示一个参考点。
- 目录匹配以厂商代码或带摘要的完整目录 ID 为准。缺少 ID 时仅认目录中的完整名称，并核对直径、刃长、全长和刃数。V9 的 D6、D10 等通用名称无法确定厂家、牌号和刀刃设计，不能移用同径参考值。上游不得把刀轨步距自动当作实际径向切宽。

## 未知材质下的微刀拦截

精确目录型号已知时，先独立比较该型号已核表列的每齿进给、切深、转速和进给。任一值高于全部已核工况的对应数值，结果写入 `errors` 并显示“超出已核对照，不可放行”。这些数字限定本版已核证据范围，不代表刀具的通用物理极限。没有超过对照也不能据此通过。未匹配工况或存在错误时，`recommendation` 为空。

|NS TOOL 型号|已核 fz 最高参考，mm/齿|已核 ap 最高参考，mm|核查条件|
|---|---:|---:|---|
|MHR230 Ø0.1，有效长 0.3|0.001875|0.006|S50C、合金钢和不锈钢、预硬钢、铜铝分组，ap 最大项来自铜铝组|
|MSE230 Ø0.2|0.0009|0.30|侧铣及开槽分列。铝合金侧铣为 1.5D，开槽仅 0.05D，不能将侧铣数值用于开槽|
|MHR230 Ø0.3，有效长 6|0.0015|0.002|长颈有效长与直径之比为 20，按原表复核导槽、排屑和实际工况|

每齿上界按每一行配对的进给和转速先求 `F/(2n)`，之后取最大值。禁止将不同列的极值组合成一个工况。参考表行用于筛查的范围大于软件可给出精确推荐的工况范围。未知材料、非对应型号、仅有刀径时，均不补猜 S/F。

## 单位与几何

[Sandvik Coromant 铣削公制公式，第 1 页](https://cdn.sandvik.coromant.com/files/sitecollectiondocuments/services/metal-cutting-e-learning/formulas-and-definitions/formulas-and-deinitions-for-milling-metric-enu.pdf#page=1)给出圆周切削速度与每齿、每转进给。按毫米和分钟计算，名义速度 `vc_m_min = π D n / 1000`，`fn_mm_rev = F/n`，铣刀 `fz_mm_tooth = F/(n z)`。球刀和圆角刀实际接触直径随切深变化，名义速度不能直接代替刃口速度。刃长、有效颈长、实际悬伸和总长要分别核对。

[Haas G84，第一页](https://www.haascnc.com/content/dam/haascnc/videos/bonus-content/ep25-tap-programming/Haas_G84_Tapping.pdf#page=1)说明攻丝进给同步与 G94、G95 的区别。输入必须预先换为 mm/min。攻丝每转前进一个导程，导程等于螺距乘头数，未提供头数时只给单头比较。螺纹铣削不使用攻丝同步公式。螺旋铣绕孔轴每圈下降为刀心轨道直径乘 π 与实际坡角正切，不能把主轴转数或刀刃螺旋角代入。

本机《铣削/（11）方肩铣.pdf》第 6 页 B110 分别列出直线坡铣与螺旋插补约束。《GC_2023-2024_CN_Milling.pdf》第 85 页 H077 分列成孔和刀心直径。《铣削/（15）立铣刀.pdf》第 170、172 页 B572、B574 说明悬伸影响与切削参数计算。《孔加工/（16）孔加工（A）.pdf》第 91–94 页 C89–C92 提示钻尖、排屑、入口平面和夹持影响。以上只采用物理约束，不移用其他产品的切削上限。上述本地文件均非运行时依赖。

## 厂商切削数据与适用边界

|系列和原始位置|限定条件与字段|
|---|---|
|[中文条件表 D-034 与 D-035](https://us.ns-tool.com/en/download/ebook/CATALOG_Vol21_2411_cn/218-219/) · [NS TOOL Vol.21 MSE230，D-033 至 D-035](https://www.ns-tool.com/en/download/pdf/CATALOG_Vol21_2408_1_EN.pdf?pi_content=61719230a01fc207036d97e1365e77873482361b947b3b592aa3038af70610c9#page=110)|仅 08-00100-00020、Ø0.2 两刃。D-034 对 S50C、SCM/SKD/SUS 区分开槽与侧铣。Ø0.2 钢件侧铣栏为空，不能套开槽值。D-035 对铝合金、铜另列。开槽轴深按该规格的 0.05D 列，铝合金侧铣按 ap 1.5D 与 ae 0.2D。以明确的 SLOTTING 或 SIDE_MILLING 等方式匹配。|
|[NS TOOL MHR230 长颈刀，第 14 页铣削条件表、第 17 页注释](https://www.ns-tool.com/ja/topics/asset/pdf/longneck.pdf#page=14)|按直径和有效长锁定 08-00200-01003（Ø0.1 × 0.3）与 08-00200-03060（Ø0.3 × 6）。S50C、合金钢及不锈钢、铜及铝分组。带星号材料按原表注释把转速与进给同时乘 0.8。表中 ap 为轴向切深，未给出的 ae 保留空值。建议斜坡进刀，长颈先加工导槽。极小刀径或较大有效长径比需要特别复核。|
|[OSG A 系列综合册 E-10，ADO-10D/15D/20D/25D/30D 切削条件和推荐方法，第 124–125 页](https://www.osg.co.jp/media_dl/flier/file/e_10.pdf#page=124)|本版录入 8712500 Ø5 和 8706600 Ø6。对 S35C/S50C ≤210 HB 或 SCM440 28–34 HRC 核对表列转速及 mm/rev 区间。采用水溶性内冷或适用的内供 MQL。按第 125 页另核导孔、低速入孔、排屑过滤及退出降速。切削参考点不覆盖接近和退刀。|
|[Dormer Pramet 2023 整硬钻头，第 37 页、R100 尺寸表及 Drilling Feed Rate Chart](https://api.dormerpramet.com/medias/SOLID-CARBIDE-DRILLS-2023-EN.pdf?context=bWFzdGVyfHJvb3R8NDIxOTgzMXxhcHBsaWNhdGlvbi9wZGZ8YURjNEwyZzNNQzg0T1RrMU1qY3pNekV3TWpNNEwxTlBURWxFSUVOQlVrSkpSRVVnUkZKSlRFeFRJREl3TWpNZ1JVNHVjR1JtfGNmZDU2NWMyMzI2MGI0ZWEzOWMxOTVjNTQyN2FlOGM4MDgwMDcwZWE3YzlkYTQ3OTg3MmE4MzA5NGYxOGVjY2Q#page=42)|R1003.6 与 R1005.1 的标称顶角 120°，系列可用孔深为 4D。排屑槽长不能替代有效孔深。进给表未列这两个精确直径，程序不插值。|

输入长度为 mm，角度为度，主轴为 r/min，所有进给为 mm/min。可选的 `process_mode` 表示明确加工方式，`hardness_hb` 与 `hardness_hrc` 不自动换算，`coolant` 以 `INTERNAL_WATER_SOLUBLE` 或 `INTERNAL_MQL` 表示明确内供。缺少实测上限时不设虚拟机床上限。目录中的孔深基准须与钻尖、全径或设计深度核清，碰撞选项启用也不代表其检查已通过。

在仓库根目录运行 `python -B tests/WorkbenchProcessLimitsTests.py` 可执行独立测试。仅使用合成参数记录和已有目录定义。


## NX 2412 复核入口

点击 XC工作台 → 工艺优化 → 复核工序参数。它按当前工程毫米单位重新读取 NX，保留模板键、实际工序和刀具来源。生成时的副本在本批报告中。旧工程只读，原工序名不改动。表值、NX 继承值和实际驱动参数分别展示。内部参数、图形显示、锁定时间和复合变步距无法直接作为切削条件，保留原生编号并注明待核。核对条件是审查提示，只有明确命中的数值规则才判定越界。

NX 属性可补充已核实的条件。以下字段使用字符串属性，无单位后缀的数值按字段所示单位填写。未知时留空，不按经验补值。名称沿用 NX 对象已有的英文属性名。

| 对象 | 属性 | 含义 |
| --- | --- | --- |
| 零件 | XC_MATERIAL 或工作台的材料和加工要求 | 明确牌号或适用材料组 |
| 零件 | XC_MAX_RPM、XC_MAX_FEED_MM_MIN | 已确认的主轴上限和进给上限 |
| 零件 | XC_HRC、XC_HB | 对应硬度标尺的材料实测值 |
| 刀具 | XC_ASSEMBLY_MAX_RPM、XC_MAX_RAMP_DEG | 刀具总成转速上限与允许坡角 |
| 刀具 | XC_STICKOUT_MM、XC_REACH_MM | 实际装刀伸出量和可达长度 |
| 工序 | XC_CUT_MODE、XC_COOLANT、XC_THREAD_STARTS | 明确工况如 SLOT、SIDE，冷却如 INTERNAL_WATER_SOLUBLE，攻丝头数 |

NX UF 参数按安装版 uf_param.h、uf_param_indices.h 读取。原生钻尖角 1016 以弧度存放，回读后转换成度。进给使用 FeedsBuilder 区分每分钟、每转、快速和百分比。刀轨步距与切深按启用的恒定模式读取。原生角度 6125 可能是未启用的模板继承值，应核对当前进刀区域的构建器和最终轨迹。XCTOOL 不自动改写机床限值，不替代机床运动、干涉和试切验证。

## R4 微刀条件试算

生成前核对完整订货号、来源摘要、直径、刃长、总长、刀尖半径和刃数。工件未注明材料、也没有硬度数据时，单独显示假设 S50C 对照，保留原工件属性为空。存在硬度却缺材料、版本或尺寸不匹配时，不得据此选择参考工况。原请求和原超限信息保留在 preflight.json。

在匹配到同一条件表的一行时，取请求值、资料值和已声明上限共同允许的转速，按相同比例降低切削进给，限制每层切深。进刀速度的相对比例仅用于路径试算。型腔用开槽工况估算，等高精修按长颈刀试算，均需再核实实际吃刀、导槽、切屑排出、刃口跳动、热处理和主轴低速适用性。降速很大时，试算结果不证明能够稳定切削。模板继承的固定坡角不能代替实测刀位和刀具允许的轴向切入能力。

确认前列出在试算进给下每走 100 mm 所需的纯切削时间。生成后以 NX 各道工时拆分微刀与其余工序。未确认图纸前不擅自删除疑似刻字和锐角，也不通过调快主轴掩盖耗时。报告内的试算方案一律不作生产批准。

## 定制单刃深孔钻

按实际入口至孔底的全深核对。先导孔及后续台阶不能直接从伸入长度中扣掉。以 Ø8 刀具、全深 325 mm 的试算为例，所需全深为 40.625D。[botek 113-HP 产品表](https://www.botek.de/online-shop/einlippenbohrer/) 的 702002134 对应 Ø8 × 40，标称范围不足。总长、刀头与刀管包络、有效钻深、实际夹持后悬伸分别记录和核对。

[DME 刃型说明](https://dmetool.com/technical-support-2/all-about-gundrilling/nose-geometries-chip-breakers/) 区分 N-126 近似平底、全平磨法及仅修底的用途。[加工中心引导条件](https://dmetool.com/technical-support-2/all-about-gundrilling/gundrilling-machines-and-more/) 涉及先导孔底形和配合、供液及主轴切换。试算包络没有实物总成证明，不能自动套用普通钻削的参数。
