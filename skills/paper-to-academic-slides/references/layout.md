# 从版面计划到可投影的源稿

## 用同一套坐标讲完一篇论文

先运行 `deck.py --source 论文.pdf --template 母版.pptx --out scan --atlas`。盘点 `inventory.json` 中的画幅、主题色、母版字号、固定对象、占位符、布局及已有页面。`atlas.json` 的页码从 1 开始，边缘数字供定位，裁切直接读取原文件。扫描件或文字被转成路径的图要放大对照。图像很多时先省略 atlas，节约时间。

在空模板上加载 `examples/grid.json` 的结构。由整稿 `grid` 统一控制版式。下列数值仅为 720 × 540 pt 的示例。默认自动避让母版和选用布局上下边缘的固定对象。特殊母版手动指定 `safe` 为左、上、右、下坐标，避开标识，已有页码设 `number` 为 false。中间水印、分组、背景、动态页脚需看模板渲染。若模板要求保留原占位符内的字形样式，走 SKILL.md 的兼容路径，该路径仅做基础文本检查。

```json
{"grid":{"author":"Author (year)","safe":[36,24,684,500],"number":true,"styles":{"title":[27,true,"183F68"],"label":[18,true,"006C72"]}}}
```

`styles` 三项依次为字号、粗体、RGB。默认标题 27、正文 17、模块标题 18、比较值及公式 21、表头和单元格 14、图注 12、来源 10.5 pt。可用角色见 grid.py 的 STYLES。按模板一次性覆盖全稿。默认 Windows 微软雅黑，Linux 用 fc-match 选中文字体，缺检测工具时尝试 Noto Sans CJK SC。可显式设置 `grid.font`。复杂公式用可编辑数学对象，脚本的 formula 只排 Unicode 文本。逐个检查希腊字母、上下标、负号、箭头、中文及回退字体。正文框关闭自动缩字。字体不可测或缺字时换已安装且覆盖所需字符的全稿字体，重新导出。禁止用相似字形替代不同数学符号。

| mode | 计划写法与选择原则 |
|---|---|
| cover | 真实封面布局和简短副标题。可单独居中 |
| modules、flow、formula | body 每行一个模块，labels 逐一对应，宜 2–3 组。按证据层次、方法顺序或公式、释义、适用范围编排。formula 首行是公式 |
| side | 一幅竖图配 2–3 组短文。先讲发现，再给比较，最后交代边界。若正文集中在一角，改 wide 或 compare |
| wide | 主图占下方全宽。正文每行需能单行显示，保留一两行。全图缩小时先选关键分面 |
| compare | 多个分面等宽排列，每图有 metric。用 plot 标定真实绘图区。正文交代共同条件，caption 统一说明轴与图例 |
| table | 原生表。columns 为正的相对列宽，highlight 为从 0 起算的关键数据列。优先保留基线、关键方法和必要对照，略去的行列写进图注或备注 |

`mode` 省略时按表格、多图带 metric、宽图、有 labels 的单图、文本模块依次推断。默认使用 layout 1，优先显式指定。新页上的 `replace` 默认为占位符索引 `[0,1,2]`，核对后指定可替换项。图注与来源分别预留空间，来源从 author、物理页范围和去重定位生成。可提供更短的 citation，完整来源留在 evidence。备注逐行去重。

## 原图和绘图区

以下为字段片段，坐标需要根据新材料重测。嵌入图的 `embedded` 从 0 起算，crop 为原图像素。无 embedded 时 crop 为 PDF 左上角起算的点，按四倍分辨率提取。缺外部矢量文字的嵌入图应改用 PDF 区域。`plot` 为裁后图像像素中的坐标轴框，默认整幅。比较时按绘图区高度等比缩放并对齐下边界，原轴范围不同须另行说明。`label_px` 为原图最小重要字高像素，投影估算低于 10 pt 会告警。未提供时列入人工核对。

```json
{"mode":"compare","figures":[
 {"page":2,"locator":"Figure 1","panel":"a","embedded":0,"crop":[0,0,600,390],"plot":[70,38,560,340],"label_px":24,"metric":"参照组"},
 {"page":2,"locator":"Figure 1","panel":"b","embedded":0,"crop":[600,0,1200,390],"plot":[65,38,555,340],"label_px":24,"metric":"处理组"}],"caption":"图 1 节选（a、b）。说明横纵轴、误差定义与样本范围。"}
```

仅当原图上下分面确实共用同一横轴、同一刻度及像素位置时，才可用 `shared_axis` 附上同横坐标区间的原始刻度条。节选要显式说明。单图可用 `{"page":2,"locator":"Figure 1","panel":"full","crop":[48,92,540,316]}`。页码和图号必须同时命中来源。看图核对轴线与分面字母，必要时在图注中转述被移出的原始图例。

## 按组别与原列核数

先独立摘录，再写文案。`facts` 例见 grid.json。每条用 `e` 指向本页 evidence 的零基索引，`anchor` 是原句或原行，`raw` 是原始读数，`value` 是页面读数，`span` 应覆盖比较对象、方向、单位与数值的完整短句。`field` 可为 title、body、caption、notes、label.0、metric.0 等。`object/group/window/direction/unit/kind` 分别记录对象、组别、时间窗、方向、单位及来源身份。无量纲用字符串 `1`。百分数不要省略 %，图中数字无单位时在对应 evidence.unit 明确百分比依据。换算须记录 derived 和 calculation。方法、定位和误差取自关联摘录。脚本比对原文、值和预先核定的短句，无法独立判断翻译与因果。漏绑数字、未明确列映射、缺图例字号、冲突会列在 science_review，逐个核对。

例如原始摘录为 `Control 8.5 ± 0.4 12%`，其中首对数为均值和标准差，最后一项为比例。显示顺序可调整，必须用 `headers` 锁定列名及单位。每行 `prefix` 去掉组别后，从 0 开始计数，负索引从末尾起算。空数组仅对应未纳入项 `—`。原表照录可用 `table_rows_in_source`。兼容路径缺映射时仅检查同一摘录能否支持整行，并对正文比较顺序与 key_data 不一致发出复核要求，不能据此认定错因。

```json
{"headers":["组别","比例","均值 ± SD（秒）"],"table":[["组别","比例","均值 ± SD（秒）"],["对照","12%","8.5 ± 0.4"]],"row_map":[{"label":"对照","prefix":"Control","e":0,"indices":[[2],[0,1]]}],"columns":[2,1,2]}
```

`conflicts` 每条记录 e、image（图内标签）、caption（原图注冲突片段）、basis（核对的正文及位置）、decision（采用何种解释及保留的疑问）。图内文字需看图转录。无法裁决的冲突不能作为确定性结论，记在 open。

## 让 Agent 只修问题页

看 `history.json` 的最近可用轮，先看缩略图，再查原尺寸 PNG、PDF 和 PPTX。逐框读 PDF 可以发现别处出现的同名数字掩盖的缺文。PNG 四区墨迹差与外接框只作预警，不能判定曲线或图例可辨。标题给已审过的 `short_title`，长引文自动尝试页范围短引。对风险页按顺序准备候选，例如下面的 `body` 需与原标签数匹配。也可以同时覆盖 mode、labels、figures、caption、notes，适合小图改用节选。涉及关键事实的短文案须保留 facts.span，否则停止并重审。不要用短句掩盖单位或方向。

```json
{"alternatives":[{"when":"wrap title","replace":{"title":"保留对象与发现的短标题"}},{"when":"leading punctuation","replace":{"body":"可单行放下的结论。"}}]}
```

只匹配队首候选。常见告警包括 small figure、fit source、overlap、height body、glyph、baseline、uneven whitespace。优先换布局或精简文案，再调整裁切和局部位置。每轮保存 plan、实际源稿、PDF、PNG、result 和 evidence。未获视觉确认、科研复核与契约检查前保持 partial。`finish.py` 检查文件摘要、告警、逐页复核记录及必填项存在性，具体契约类型、专业判断和讲述时间由 Agent 核验。更改后重建并重签，禁止沿用旧预览。
