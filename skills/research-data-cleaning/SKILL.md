---
name: research-data-cleaning
description: 按工单和逐指标字典清洗已发表科研汇总表，处理编码、单位、缺失、检出限、QC 和重复键，生成逐行变更、可用值及可复核质量报告。适合转录故障核查和清洗交付。
---

# 汇总表清洗与复核

先确认原表的一个单元格代表什么。保留每个已发表值、限定符和原始精度。只修工单允许且证据唯一的存储或编码故障。禁止从组均值、邻行、图形或分布反推总体、补齐缺失或无效值。没有隐藏答案文件依赖。

## 执行顺序

1. 读 /input/case.json、/input/task.md（若路径不同按实际定位）、材料清单与实际附件。列出 case_id、output_contract 每个字段的类型、粒度、必交文件和判定条件。读工单、字典、指标单位与 QC、表头与注释，再看数据。需要原文时核对表号、页、行、列及脚注。遇标签与内容不符以实际材料为据。缺工单或定义时只列可证事项。
2. 在 /app/work 建独立目录。先记来源文件、SHA256、表和记录范围、规则出处、未决项。在 /app/output 尽早保存真实部分结果，按原契约标明未完成字段与原因。不要拿 examples 代替输入。先抽查真实零、非数值、负值、首末行和重复键，再跑全表。
3. 参照 examples/rules.json 从当前材料重新写 rules.json。逐指标列出源单位到目标的正乘数、目标单位下的闭区间、标志及特殊值。source 写工单出处，ref 写字典行与 QC 依据。十进制常数用字符串。明确空串缺失后才配置空串。ND、NA、-999、0 含义逐项查证。limits=true 仅接受严格小于号紧接十进制上界；其他限定符按原语义单独处理。QC 仅 pass 可放行，invalid 留空，review 或未知待核。禁止用默认通过掩盖缺失的 QC。
4. 输入适配见下。执行清洗与核验，先在工作目录运行，成功后把完整审计目录复制到 /app/output/audit。失败时保留错误类型和受影响范围，另开目录重试。Python 3.10+ 标准库，无安装、随机性或在线依赖。以下路径中的 table.txt 是当前案例的实际长表。

```sh
cd /app/work
S=/skills/weekly-skill/scripts
python -B "$S/clean.py" table.txt rules.json audit
python -B "$S/clean.py" --verify audit
```

5. 从 clean.csv 生成工单指定的列名、行序、宽窄格式、隔离表或修复清单。**只有 decision=keep 的 usable 是可用值**。candidate 只供核验，可能越界或为上界。不要把缺失写成 0。保留 record 与原坐标的双向索引。逐字段附问题、动作、原值、新值、单位、规则号和影响范围。按字典处理数值显示位数，原字符串留在 raw。若要求统计假设、选图依据，说明汇总粒度、分母及适用限制，未做则注明不适用。
6. 读回最终文件，按原坐标分别核对输入记录、拆分单元、交付行、排除项、重复组和每类异常。决策互斥合计等于输入长表行数，issues 可重叠。重算导出行数与单位，逐一检查 source → raw → candidate → usable → 最终表。按要求生成报告；若使用不同分母，写清分母和筛选条件。检查每个路径可打开。

## 输入适配与保守处理

脚本接受有唯一表头的分隔文本，一行一个指标值，四个不同字段映射 metric、value、unit、qc。编码和单字符分隔符须明确，严格解码。仅在工单授权时用 trim 去两端空白。日期时区、全半角、微符号、百分比、十进制逗号、乱码等不能凭相似性替换。

宽表、复合值、多个来源或显式注入的字符故障需要在工作区写适配脚本，并一并交付。先逐字节快照原文件；按工单指定的列组逐格展开，保留空格和空单元，另存长表记录号到文件、表、行、列、原文、故障规则、修复前后文本的映射。若单位来自列头，记录列头出处。按键串接前检查关系基数；避免多对多放大。多表需要同查重复时统一列语义再纵向拼接。回查展开数等于选中单元数，逐格反向定位。缺必需字段、非乘法换算、不同 QC 联动、特殊优先级或键语义不符合时按工单改工作副本并测试，禁止编造占位字段强行通过。无法证明可逆的修复隔离待核。

key 包含工单规定的完整身份维度（如组别、时间、统计量类型），脚本还按指标分组。missing_keys 可列键缺失码。缺键不成组，冲突组全部待核。只有授权同值留首条时才设 collapse=true，要求换算值精确相等、无问题且除数值与单位外所有原字段相同。原精度本身有区分意义时关闭折叠。group 指向第一条逻辑记录。任何近似关系只作提示。

## 审计包与结果

- source.bin 为脚本输入原字节。rules.json、clean.py、run.json 保存规则、代码、环境和哈希。用副本 clean.py 及 source.bin、rules.json 重跑至新目录。适配时另附原始快照与适配代码。
- clean.csv 每条记录一行，从表头后第 1 条逻辑记录编号。raw、key、issues、trimmed 是 JSON。state 记录原值类别，QC 无效可与数值状态并存。withheld 表示规则规定不使用，duplicate 表示等价副本，review 待核。按文本读取，避免电子表格自动转换。
- quality.json 按全部输入及各指标分别计数，missing_rate 仅计 missing / 对应全部行，空表为 null。converted 计有候选且源单位文本与目标不同的行。fields 给出原字段空白和去空白数。processed 只说明脚本完成。无数据或有待核则 partial。
- 必须实际写 /app/output/result.json。以原 output_contract 为准，在 /app/work/draft.json 填入全部字段、原 case_id、主结果、status、sources、uncertainty 和 change_records。来源细到文件及行列，列出未决记录和待查证据。区分缺材料、语义不明、运行失败，保留能完成的部分。禁止把缺件报成成功。
- 契约允许扩展且只有一个审计包时，令 change_records 为 "audit/clean.csv"，quality 为完整 quality.json 对象，待核时 status 为 partial 并解释。运行 `python -B "$S/finish.py" /input/case.json /app/work/draft.json /app/output/audit`。它检查常见字段列表或映射的顶层键、ID、审计表和报告后写 result.json。它不验证嵌套类型和科学语义。若契约封闭、字段结构不同或多包，直接按原契约写文件并在工作区实现对应检查，把额外审计信息放到允许的附件。逐层检查必填、类型、枚举、非空要求和引用，重新解析 JSON 后再结束。

## 最小示例（自造）

从本 Skill 根目录运行，demo 必须是新目录。

```sh
python -B scripts/clean.py examples/table.txt examples/rules.json demo
python -B scripts/clean.py --verify demo
```

示例输出为 12 条中 keep 3、withheld 4、duplicate 1、review 4。第 5 条 1200 mg 换为 1.200 g，第 6 条只留审计记录。第 7、8 条相互冲突，均不输出可用值。详见 examples/README.md。修改规则时保留旧版本，重跑示例并为新增规则加入边界样本。
