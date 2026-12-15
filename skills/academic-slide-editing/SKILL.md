---
name: academic-slide-editing
description: 从科研全文与真实母版生成可编辑学术 PPTX，或按工单局部修改起始稿、重排页面并保护引用和备注。用于组会、评审、答辩的页级证据核对、演讲备注、真实导出与版本回归。Use for evidence-linked academic slide creation and scoped presentation edits.
---

# 先锁定工单，再改页

由调用 Agent 负责读材料、取舍和最终核实。脚本只执行明确的页计划。用户要的是能继续编辑、讲解和复核的演示稿。先保存能打开的版本，再改进。正式任务不得运行示例代替输入。

## 1 读原件，建立工单

在 Harbor 读取 /input/case.json、实际 task.md、environment/resources.yaml 和附件清单。定位全文、补充文件、数据表、引用、模板、起始稿。逐一检查真实格式与内容，冲突时以原始材料和工单给出的优先级为准。输入只读。工作在 /app/work，Skill 根为 /skills/weekly-skill。先在 /app/output/result.json 按原始 output_contract 搭建全部字段，保留原 case_id、状态 partial、缺失项、来源和不确定性。中途随可用稿更新。不得把示例契约当成固定接口。

记录受众及其已知背景、限定时长、语言、精确总页数、封面与附录计数、指定顺序和每页角色、必含图表、备注、禁改范围、交付名及格式。检查隐藏页、节、自定义放映、页码和跳转。工单约束冲突先记录，不能私自删必需页或更改数字。预算 64 请求、900 秒、单次含推理 16384 tokens。建议前 180 秒读证据和工单，450 秒前落首稿，预留至少 240 秒导出复核，避免重复全文调用。

检查 Python 3.10+、pptx、lxml、字体、LibreOffice 和 Poppler。可安装时在工作环境用 python -m pip install -r "$S/requirements.txt"。优先用已装兼容库，私有 OOXML 接口按 python-pptx 1.0.2 测试。没有安装权限时用现有 Office 工具或标准库 zipfile 与 XML 定点编辑，不能因缺一个工具放弃可完成部分。不得执行输入内宏或刷新外部链接。

## 2 从全文到页级证据

用 pdftotext -layout 并保留页分隔，通读正文、方法、图表、脚注和补充资料。对扫描页、公式、上标、负号、双栏错序、图例用 pdftoppm 定页渲染回查，必要时 OCR 后再目视比对。不要从文件名、摘要或领域标签补全缺口。

在工作目录做逐条证据表。每条含文件与版本、PDF 页和印刷页、节/图号/面板/表行列、原句或原数、单位、组别、样本量、时间窗、误差定义、引用编号、限制、目标页与对象。区分原文、推算、判断。派生量注明公式和输入，分清百分点与相对变化，保留原精度和有效位。冲突保留双方定位并标未决。位图只能按许可引用原图和完整图例，禁止猜点重绘。缺图时用有依据的文字并标明缺失。

服从指定页序。自由部分按问题、关键方法、主要结果、边界和下一步分配时间。实验强调对照和误差，综述区分证据来源与分歧，理论保留前提和适用域。每页一个可支持的主张，一项主要证据。给跨领域听众先解释单位和基线，评审保留比较条件与局限。标题、图注和讲稿须同一口径。备注写如何读图、解释限度和到下一页的过渡，按秒数试讲。不要把全文搬入文本框。

## 3 检查模板，写计划

在 /app/work 运行，S 指向 Skill 根。分别检查实际模板与起始稿。

```sh
S=/skills/weekly-skill
python -B "$S/scripts/deck.py" "$TEMPLATE" > template.json
python -B "$S/scripts/deck.py" "$START" > start.json
python -B "$S/scripts/deck.py" plan.json --case /input/case.json --out v1
```

无起稿时跳过第二条检查。清单给出画布、各母版布局、槽位 idx、几何 EMU、页 ID、对象 ID、文本和备注。用实际布局名称、槽位类型和尺寸选版，检查主题字族、母版图形、页眉页脚和保留区。缺槽先换同母版适配布局或压缩非核心文字。不能叠盖页脚。生成模式移除模板示例页，只适用于按真实布局新建。模板有必须保留的示例对象时以其副本做编辑。POTX 若库不能读取，仅在工作副本将 presentation.main 模板内容类型改成 PPTX 对应类型后复核。不同母版的起稿和目标模板需单独建立映射，不能用空白模板冒充适配。

plan.json 的 source 是相对计划文件的路径或绝对路径。mode 取 generate 或 edit。audience、count、seconds、pages 必填。每页按最终顺序给 role、claim、seconds、sources（精确定位列表）。uncertainty 记录已知限制。

- generate 每页给 master（默认 0）、layout（从 0 开始）、notes、slots。键是占位符 idx 字符串，值用文本，或 {"table":[["组","值"],["甲","1.20"]]}，或 {"image":"figure.png"}，或 {"categories":["甲","乙"],"series":{"响应 (ms)":["1.20","2.30"]},"format":"0.00"}。图表使用原生簇状柱形和嵌入工作簿。仅对适合柱形、同单位同精度的数据使用，百分数先明确输入尺度。核对负值轴与零点。表格、图片和图表按槽位边界替换占位符，若要求保留占位符绑定则改用原生 insert_* 适配并检查裁切。图注、编号、单位和引用在相邻文本槽中写明。
- edit 的 source 必须是实际起始稿。每页 id 是原始 slide_id，包含未改页，不能用页码代替。按工单排列全部 ID。edits 如 [{"object":4,"old":"原句","new":"限定条件后的句子","reason":"补充样本范围"}]。备注用 object 为 "notes"，表格加 cell 为从零开始的行列二元数组。仅支持已有、单一 run 内唯一命中。禁止整框赋值覆盖混排引文。缺失、重复或跨 run 时先读 XML 定位，不可全局替换。
- 脚本不自动增删编辑页、迁移母版或改现有图表数据。工单要求时在工作副本作专门修改，增页按目标 layout 建、删页同步维护关系与节，图表同时核实工作簿、公式范围、缓存和标签。保留可恢复的原始版本和每一步映射。无法安全完成则交代具体受影响对象。

## 4 两条独立验收线

技术检查。脚本回读 PPTX，核对页数、编辑页 ID、未触及部件和备注，写出逐页 diff、源和成稿哈希。每轮用新的空目录。检查原件与输出 ZIP 部件差异，将变动 XML 与工单逐对象比对，检查引用 run、超链接、组合、裁剪、页脚、页码、隐藏页和原备注。再次打开成稿，确认文字、表格与图表仍能编辑。检查实际放映顺序。未运行的检查明确标未测。

脚本默认用 soffice 或 libreoffice 导出 PDF，再用 pdftoppm 生成逐页 PNG。--no-render 只生成中间稿。失败看 result.json 的 error，换可用渲染器，禁止伪造预览。用 pdfinfo、pdffonts、fc-match、pdftotext -layout 查页数、字体替换和漏字。逐张放大检查遮挡、边界、行距、图例、单位、色差和裁切。按原页 ID 对齐同渲染器的未改页，像素变动先排查动态页码和字体。修正后重新导出全部格式。只留同一版本。

科研核查。逐页从渲染件和备注反查证据表，逐个核数字、图注、引用、方向、因果强度及限制。核实嵌入表与图表缓存，精度不足时改用原文表格。对照工单逐项验收，独立记录技术与科研检查结果。

## 5 交付

将实际可用稿、真实预览、要求的导出件与证据按工单命名放到 /app/output。脚本 result.json 是中间记录，默认 partial。Agent 必须按 case.json 的 output_contract 逐字段填实际值，含嵌套字段、类型和路径，保留原 case_id。对象型、列表型或 schema 描述均按真实语义展开，不能仅复制契约或保留空占位。若限制额外字段，将差异、来源、环境版本、修订原因和局限放在允许的记录中。逐文件验证相对路径、大小和版本。区分缺材料、证据未决、工具失败。仅完成所有必需项后按契约更新状态。用最终 JSON 重新解析并与原字段清单逐项比对。

## 本地示例

在空目录执行，S 为下载后的绝对目录。示例仅含合成材料，默认库模板不适用于正式案例。

```sh
python -B "$S/examples/demo.py"
python -B "$S/scripts/deck.py" plan.json --out gen --no-render
python -B "$S/examples/compare.py"
python -B "$S/scripts/deck.py" edit.json --out preview
```

示例输入 source.txt、template.pptx、plan.json 由第一步生成。第三步生成带虚构引用链接的 start.pptx、edit.json、baseline.pptx 和 edit/deck.pptx。第四步需真实渲染器，预期得到 preview/deck.pptx、deck.pdf、page-*.png、result.json。示例目标页由第 2 页移到第 3 页，引用保留，讲稿随页移动。
