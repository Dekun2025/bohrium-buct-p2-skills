---
name: academic-slide-template-adaptation
description: "把论文、图表与已有学术汇报迁入指定 PowerPoint 模板，按真实母版和版式填充占位符，保留可编辑内容与讲稿，逐页核查来源、图号、字形和导出偏差。Use for academic PPTX template migration, reformatting and export review."
---

# 将研究汇报迁入目标模板

先让 Agent 通读原文和原稿，选择主张与版式。脚本负责对象迁移、导出和读回，Agent 对照实际页面、讲稿与原文作判断，按对象修订后复查。遇到固定页数、时间、受众、语言、命名和交付字段时，逐条服从实际任务。不要用示例作为正式输入。

## 先锁定交付与事实

1. 读 /input/case.json、实际 task.md、环境提供的 environment/resources.yaml 和全部附件目录。对照文件内容辨认目标模板、起始稿和科学来源。记录 case_id、原始 output_contract（含嵌套结构）、必交路径、受众、页数、时长、必须保留的页和对象、禁止改动项。字段冲突回查原文，无法消解就列出两种口径。工作放 /app/work，最终件放 /app/output。先在那里写含所有契约字段和缺项原因的 partial result.json。不得向外发送原始材料。
2. 全文逐页读 PDF。例如用 PyMuPDF 提取带页码文本并栅格化核对图、表、公式、脚注和附录。扫描页借助可用 OCR 再看原图。对每项主张记文件、PDF 物理页、印刷页/节、图号与子图、短原句、单位、样本、条件、区间、限制及置信度。标签和起始稿都可能错。把原文值、独立复算、推断分开，先用简单已知值校验计算，再核关键差值、分母、误差类型和有效位。无法验证的数值不写成事实。引用只摘必要片段。
3. 把论证写成问题、方法、结果、适用边界和结论。按听众确定术语解释。每页写一个可验证主张、讲稿过渡、秒数和来源。主观取舍写明依据、可接受替代和不确定性。逐项核对起始稿，记录保留、纠正、合并和舍弃的理由。时间和页数取自任务，不自行增加附页。

## 运行与映射

需要 Python 3.10+ 和 requirements.txt 中的 PyPI 包。先试 import pptx, PIL, fitz。允许联网时可用 python -m pip install -r requirements.txt，离线优先已装兼容版本。默认导出使用 PATH 中的 LibreOffice Impress（建议 7.6+，独立临时配置，100 秒超时）。Windows 已装 PowerPoint 及 pywin32 时可选 --engine office，仅打开可信文件。--engine none 留下可编辑稿并报告未导出。缺包时用现有 OOXML ZIP/XML 工具保留模板关系、写占位符，另用可用的 Office 渲染器、pdftotext 和 pdftoppm 核查。不能运行的步骤逐一披露。

```sh
S=/skills/weekly-skill
mkdir -p /app/work /app/output
cd /app/work
# 按实际文件名替换，下列两个清单分别生成
python -B "$S/scripts/adapt.py" /input/target.pptx target.json --inspect
python -B "$S/scripts/adapt.py" /input/draft.pptx draft.json --inspect
# Agent 编写 plan.json 后执行，每轮用新目录
python -B "$S/scripts/adapt.py" /input pass1 --plan plan.json
python -B "$S/scripts/review.py" pass1
```

看清单中的 size、masters、layouts、slots、slides、notes、主题颜色和字体。坐标单位 EMU，每点 12700。先渲染模板和起始稿，看完每页，识别版式外的校徽、页码、页脚、图注和安全区域。封面优先居中标题与副标题，方法用标题正文，图文用双栏，结论回到正文版式。以实际槽位类型、尺寸和投影效果选择 layout，显式指定 idx，避免靠英文版式名或固定序号猜测。确认母版与版式中共有的装饰未消失。脚本从目标 PPTX 移除示例页后建页，保留母版、主题和布局。仅在示例页上的必需元素需另行迁移。若要求原位编辑、保留动画、公式、组合、交互链接或复杂原生图表，先复制原稿，在副本中保留相应部件及关系并逐项修改，不能用重建模式宣称无损。POTX 先在工作区用 Office 另存 PPTX 并核对母版。

### plan.json 约定

从 examples/demo.py 生成样例查看完整 JSON。路径相对输入根，派生图可用工作区绝对路径并注明原图出处。

- template、可选 starter、audience、count、seconds、uncertainty 数组、pages、fields。fields 将原契约字段映射到实际值，字符串 @pages 展开为逐页记录。文件值使用相对最终目录的实际文件名。
- 每页 layout 为从零开始的 [母版序号,版式序号]，start 为起始页码（从 1 开始），seconds 为讲解秒数，notes 为实质讲稿，changes 为修订数组。sources 每项含 file 和精确短 quote，PDF 另给 page，文本给 line（均从 1 开始）。其他材料给 locator 并人工核对。可附 panel、confidence、calculation、limits 等。图号同时出现在来源、可见正文或图注和对象的 ref。脚本只做字面提醒，中英别名、子图与跨图比较由 Agent 核实。
- title、body 可填字符串或对象，如 `{"shape":3,"idx":1,"text":"核实后的文字"}`。shape 指起始页形状 ID，省略 text 直接读取原文字，提供 text 表示有据修订。默认继承字号、颜色和位置。多段用换行。缺槽先换版式，再考虑显式 box（左、上、宽、高，单位点）。pt 仅在有依据时覆盖并记录。多个独立正文槽、图、表、图注、页码放入 `items` 数组，每项给页内唯一的 `key`。文本默认 `role="text"`，图和表用 `role="visual"`。保留可编辑的独立对象。
- 可选 visual 如 `{"idx":2,"shape":4,"ref":"Fig. 1"}`。可读取原稿图片或简单表格，也可用 file 指原图、cells 给矩形二维表，或用 kind、categories、series 建原生分类图，例如 `{"idx":2,"ref":"图2","kind":"COLUMN_CLUSTERED","categories":["A","B"],"series":{"读数 (mV)":[10,12]}}`。只在原数据确实支持时重绘，核对顺序、轴起点、图例与不确定性。图片完整等比内接，记录像素、比例误差和有效 PPI。图内文字仍属图片。独立对象位置不会随占位符移动。原图裁切、旋转、透明背景和矢量图需另验。必要时从 PDF 精确截取包含坐标和图例的区域并记录裁切框。

### 多栏、缺槽与原稿覆盖

以下为单页的局部示意，另补齐实际讲稿、秒数、来源等。主标题可直接用 `title`。在这个例子中，原稿对象 4 和 7 分别进入目标左右两栏，图注沿用目标第 3 槽。`shape` 是源页对象 ID，`idx` 是目标布局的占位符编号，`key` 用于之后的局部修改。

```json
{
  "layout": [0, 3], "start": 2, "title": {"shape": 2, "idx": 0},
  "items": [
    {"key": "left", "shape": 4, "idx": 1},
    {"key": "panel", "role": "visual", "shape": 7, "ref": "Fig. 1", "idx": 2},
    {"key": "caption", "text": "Fig. 1 · Paired readings (mV)", "idx": 3}
  ],
  "omitted": {"8": "旧页脚由目标母版替代"}
}
```

- 需要双图时给两项不同的 key、idx 和 ref。表格可用 `widths` 指定相对列宽，例如 `[4,2,2]`。正文可选 `after`（段后点数）、`align`、`bold`、`font`、`bullets:false`，优先继承。不要在图片槽填正文。检查清单中 `fixed`、母版形状和样例页上的独立装饰。自动页码、日期、页脚等特殊占位符不会作为普通槽复制，必要时按模板另补，逐页确认。
- `layout:"auto"` 遍历各母版，按能匹配的对象数、空槽数量和面积选候选。无效序号会告警并尝试替代。它不知道哪个版式最合适。指定版式缺槽时回看 `warnings`，优先换候选或改排。只有确认有安全区域才手动指定 box。横向多分面图优先通栏，近方形图可与文字左右并排。
- 每个起始页的未用对象列在 `unmapped`，用 `omitted` 按源形状 ID 写实际合并或舍弃理由。完全合并掉的源页在计划顶层 `omitted_pages` 按源页码解释。迁移失败的图片仍计为未映射。重建会丢失富文本局部样式，复查上下标、链接和特殊符号。

## 每次生成后

先把可用的 deck.pptx 和当前结果保存到交付目录，再改下一轮。检查 result.json 的 issues、pages[].warnings、unmapped、mapping、changes、pdf 和 audit.json。退出码 1 表示有待办或运行失败，0 仅表示脚本未发现告警。脚本不会替你判定科研正确性，状态初始始终为 partial。

1. **科学核查**。先看 `python -B "$S/scripts/review.py" pass1 --page 3`，对每页重复或一次指定多个 `--page`。`review.json` 的 `objects[].actual`、`notes` 由重新打开成品取得，`source_excerpt` 来自引文命中的实际源文件邻域，`render` 来自同轮 PDF。对照原始材料与预览，独立核实，不能只看计划和告警。若表题概括与单行数据冲突，说明口径并收窄主张。若出现派生比例，独立复算后再判断。逐页回到原图、数据、原句和注释，检查图号、单位、方向、样本量、关联与因果、适用范围。literal_match 仅查去空白后的字面命中。按清单解释所有未迁移对象，核对必要的备注与讲稿。缺图时先找原 PDF，确实缺失就标明缺失，不能编图。
2. **模板核查**。重开实际文件，按 slide→layout→master→theme 与目标清单比较，确认文本 placeholder idx 和 local_geometry、主题哈希。另存副本改母版标题色再渲染，看对应页是否跟随。抽改正文和表格单元格后重开。检查原有样例字、页脚和页码。切勿交付扰动副本。
3. **逐页看图**。比对真实 PPTX 直接渲染和 PDF 的 page-N.png，核对分页、图像、标题基线、段距、符号和字体。仅有 PDF 栅格时明确只有一条渲染路径。用 fc-match、fc-list 和 PDF 字体清单比对中英文字形，缺字时改用环境已有且覆盖目标字符的字体并记录替代。检查投影对比度。先删冗余、改断行、移解释到备注、换大槽，最后才按模板阶梯调字号。没有规定时可先试标题 32、正文 24、图注 16 pt，段后 6–10 pt，避免挤压行距。碰撞和行框检测是启发式，不能发现所有裁切。逐页登记发现、修复、复查、剩余偏差及工具版本。
4. **局部修订**。把同轮发现的问题合成一个 `patch.json`，每项记页码、对象键和原因。下面只演示接口。将 `deck_sha256` 换成当前 review.json 的值，将内容换成核实后的实际修订。

```json
{
  "deck_sha256": "从本轮 review.json 复制",
  "edits": [
    {"page": 3, "key": "title", "text": "核实后的标题", "reason": "修正比较条件"},
    {"page": 3, "notes": "核实后的完整讲稿", "reason": "补充适用边界"}
  ]
}
```

```sh
python -B "$S/scripts/adapt.py" /input pass2 --revise pass1 --patch patch.json
python -B "$S/scripts/review.py" pass2 --before pass1
python -B "$S/scripts/review.py" pass2 --before pass1 --page 3
```

脚本在上一轮 PPTX 副本上修改并整册重新导出。可改 `text`、文本样式、`box`、图片文件 `replace`、表格 `cell:[行,列,值]`（行列从 0 开始），也可按页替换完整 `notes`、`sources`。`box` 会覆盖位置继承。独立图表可用 `idx` 重新对齐当前布局的另一空槽，`reflow:true` 重新按记录的槽位计算。图片仍完整等比内接。`history` 记录修改，`changed_bbox` 指同种预览的变化像素外框，空值表示像素一致。备注、表格数据和来源还要读回核实。重排页序后比较前先人工对齐页码。无渲染器时不能作视觉验收。

改版式、补缺失对象或更换模板时，把已确认的修订合并回计划再重新构建。旧补丁、错误对象或修改失败时保留前一版，核实新文件再生成补丁。禁止以相同输入盲目重试。

5. **对齐原始交付契约**。整理 /app/output 中的可编辑稿、真实导出件、预览和题目指定材料。若改名，同步修改所有路径和哈希。逐键核对原始 output_contract，含嵌套、字段类型、枚举和文件存在性。脚本核对 case 顶层或 constraints 下的 count、seconds、audience 字段。只写在 task.md 或其他结构里的要求由 Agent 单独核对。脚本识别常见字典、列表和 properties，特殊结构、同名字段冲突、严格禁止额外键时由 Agent 按原结构重写 result.json，将审计详情另存。保留原 case_id，记录来源、变更、局限及完成状态。区分缺材料、无法判断和运行错误。只有全部请求和复核完成后才按契约更新 status 和 review。

预算为 64 请求、900 秒、每响应含推理 16384 tokens。建议前 200 秒完成材料与契约清点，500 秒前保住第一版，余下时间优先修复科学错误、缺页和导出问题，最后 90 秒冻结内容并逐文件核对。工具失败时避免无变化重试。

## 最小示例

在技能根目录执行，使用尚不存在的输入和输出目录。

```sh
python -B examples/demo.py sample
python -B scripts/adapt.py sample/target.pptx target.json --inspect
python -B scripts/adapt.py sample demo-out
python -B scripts/review.py demo-out --page 3
```

示意输出为 demo-out/deck.pptx、deck.pdf、page-1.png 至 page-4.png、audit.json、review.json、result.json。验收时看第三页三组配对差是否均为 2 mV，末页是否限定单个传感器。示例使用自造记录。修改依赖版本后重跑示例，特别复查私有 OOXML 接口、主题与版式。
