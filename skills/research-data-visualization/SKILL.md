---
name: research-data-visualization
description: 从真实科研表格或 SQLite 制作可复核的散点、分组均值和时间趋势图。用于需要出版尺寸、图注、源行映射、复跑代码和视觉检查的任务。
---

# 逐点核对科研图

## 快速运行

在本目录用 Python 3.10+。先检查现有环境，允许联网的本地环境可从 PyPI 安装。运行不依赖网络。中文优先使用系统 Noto Sans CJK SC、思源黑体或微软雅黑，字体须具有相应使用和嵌入许可。

```sh
python -m pip install -r requirements.txt
python -B scripts/plot.py examples/plan.json demo
python -B demo/plot.py demo/plan.json replay
```

示例数据为虚构的独立观测，每行含处理类别和浓度（mg/L）。示意输出为 demo/figure.png、figure.pdf 和 caption.txt，对照组两点均值为 3，样本 SD 约 1.414。输出目录必须尚不存在。全流程另见下文。

## 平台执行顺序

1. 在 /app/work 执行。先读 /input/case.json、task.md（按实际挂载位置找）、可见的 environment/resources.yaml、数据字典、附件和约束。列出原始 output_contract 每个键、嵌套类型和验收文件。立即在 /app/output/result.json 保存 case_id、原契约各键的初始值、partial 和待办。预算 900 秒、64 请求、每响应含推理 16384 token，前 300 秒完成第一张图，留 150 秒核查。材料缺失时写明缺什么，歧义写待确认，执行错误写实际错误。
2. 打开实际数据，抽查首尾、列类型、行数、缺失码、重复和单位。SQLite 只读查看 sqlite_master、PRAGMA table_info，按键对照快照和数据库的计数、极值、类别和冲突行。有多个版本记录具体来源和差异，不按名称或行数选答案。不得合并重复来源。按要求另存查询、结果和失败记录。若需转换、连接、过滤、统计或重命名，保留源文件哈希、主键映射、前后计数、转换脚本和规则。每个输入只取允许交付的数据，脚本会复制整个源文件。
3. 按下表和任务写 /app/work/plan.json，source 用真实绝对路径，case_file 设为 /input/case.json。调用一次生成一个独立面板。所有命令中的路径按实际环境核实。

```sh
cd /app/work
export MPLCONFIGDIR=/app/work/mpl
python -B /skills/weekly-skill/scripts/plot.py plan.json /app/output/panel-A
```

4. 检查下述证据和实图。按任务补充实际发现、解释、限制、所需统计、图注语言及其他交付物。多图用不同 panel 和目录，逐个引用。将原契约要求的答案直接写为 review.json 同名键，并写 status、review_notes、uncertainty、sources、changes，保留全部异常与处理依据。引用文件相对 /app/output。执行合并并重新读取最终 JSON，逐键核对类型、路径和值。不要把脚本运行成功当作任务已完成。

```sh
python -B /skills/weekly-skill/scripts/finalize.py /input/case.json /app/output/panel-A review.json /app/output
```

合并器支持键值字典、字符串或 name 对象列表、properties、fields、required_fields、required 常见结构。保留原契约和面板运行记录，校验案例一致性。它只检查顶层缺值，无法推断自定义契约或科学结论。若遇字段冲突、复杂嵌套或自定义类型，直接按原契约编写最终 JSON，逐项验证，辅助元数据放单独文件。未核实标 partial 并写明受限项。只有证据、类型、可视检查和任务都通过才可标 ok，遵从实际规定的状态词。

## 选图与参数

必填 source（相对计划或绝对路径）、kind、x、y、title、xlabel、ylabel。标签写全变量和字典单位，无单位明确无量纲，未知注明未知。可选 citation（数据出处）、panel（默认 A）、font、width_mm、height_mm、dpi，默认 89×76 mm、320 dpi，支持宽 60–300、高 50–300 mm 和 300–600 dpi。其他规格按任务另写适配，固定画布，不用紧边裁切改变尺寸。

|目的|kind 与额外字段|判断依据|
|---|---|---|
|两连续量关系|scatter，可加 group 分类列或 color 连续列及 colorlabel|原值定位，不连接无序记录。密集重叠检查透明度或另做分面，相关不推因果|
|有序变化|trend，数值 x 或 date 如 %Y-%m-%d，按系列排序|显式无效 y 且 x 可定位时断线。完全缺行无法自动识别，按采样设计补缺测标识。重复时间先确认重复测量口径|
|独立观测的组间均值|mean，x 为类别，可设 group|按首次出现顺序错位点图，避免面积和截断柱。每格算术平均和样本 SD，单例不绘误差线。离群、配对、偏态或要求分布时优先原始点、配对线或另绘分位图|

长表 group 为列名。宽表 y 可为同量纲列名数组，逐列计有效数，不能再传 group。连续色标仅单系列散点，viridis 覆盖实际最小至最大。超过五系列或十横轴类别分面，固定共同量程与顺序并复核图例。不要用双轴混合量纲。全部内置轴为线性，时间坐标为 Matplotlib 日期数值。任务要求对数时另写绘图副本，先核实正值、底数、单位及非正值处理。

输入为 UTF-8 带表头 CSV（delimiter 可改）、JSON 对象数组（可用 key 选一层）、SQLite（table 指定表，按读取顺序编号）。列名唯一，数值用十进制，默认 missing 为 ["","NA","N/A","null","NaN"] 及空值，文本值去首尾空格。保留重复，仅对非聚合系列按 y 的 1.5 IQR 标记可疑点，不自动删。按字典另查范围和逻辑冲突。无独立性或检验依据不标星。若要求显著性，须另存原假设、组别、配对设计、检验、效应量、原始及校正 p、阈值和计算代码，再在对应位置添加并重验。空间比例尺只在有空间标定时使用。模板不含检验或空间图。

## 验收和恢复

- 从 input.* 与 records.json（查询或解析顺序，首条记录编号 1）复算 marks.json 的 rows、field、group、source_x、x、y、n、sd、color。分类 x 为显示偏移。核对排除数与原始记录数，宽表按观测计。脚本比对 Matplotlib 对象坐标、误差端点、图例文本及连续色限。检查 audit.json 的范围、刻度、样式、字体、像素和版本。图注须与面板及实际误差定义一致，SD 不能当成 SE 或 CI。
- 打开 figure.png、gray.png 和 deutan.png 在目标栏宽检查图例、遮挡、缺字、裁切和系列区分。模拟使用 Machado 等 2009 的 deuteranopia 100% 线性 RGB 矩阵，仅作筛查。PDF 用可用的 pdffonts 或 PyMuPDF 检查嵌入字体与页面尺寸，渲染后再看。无工具注明未查。缺字换有覆盖的授权字体，或用字典认可的英文别名并留映射。标签重叠优先改宽度、缩短标签或分面。
- result.json 留存来源 SHA256、版本、变更与告警。缺字段、查询失败或无有效记录查看 failed，渲染异常先保留 marks 和快照，换新目录重试。无权限时在工作目录暂存并告知无法交付的位置。超大图和大表受内存限制。复制运行目录到另一处，以其中 plot.py、plan.json 重跑，比对 marks 与图注。同版本同字体可再比 PNG。维护时同步更新计划、示例和验收记录。
