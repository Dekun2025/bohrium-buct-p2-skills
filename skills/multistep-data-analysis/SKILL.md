---
name: multistep-data-analysis
description: "科研工单需要从表格、JSON 或 SQLite 生成可回算的分组描述统计、清洗记录、图和报告，或在中断后验证再恢复时使用。"
---

# 实验数据复算工作流

## 在 Harbor 执行

1. 先读 /input/case.json 全文、/input/task.md（或 /app/task.md）、实际数据字典、授权范围和可见的 environment/resources.yaml。列出真实材料路径，检查预装 Python、sqlite3、matplotlib 和字体。记录快照版本、来源署名、字段语义、单位、缺失码、样本主键、组别和工单的每条验收条件。逐个核对 output_contract 的名称、层级、类型和文件路径。严禁根据数据集名称、行数或示例推断答案。
2. 对 SQLite 以只读连接查 sqlite_schema、PRAGMA table_info 和行数，核对键唯一性、连接前后数量、缺失与样例值。若库和文本并存，核对字段、版本与按键值或整行多重集合的差异。依据工单选权威源，写明差异，不能直接拼接两份同源样本。必要时分别跑到独立目录。字典与实际冲突则保留两种证据，未解决的单位或分组标 partial。
3. 在 /app/work 参照 examples/plan.json 新建 plan.json，逐项填写下表。在该目录执行 `python -B /skills/weekly-skill/scripts/run.py`。首次计算尽早完成，预算共 64 次请求、900 秒、每回复含推理 16384 tokens。留出最后 120 秒检查与保存。不要运行自测替代本例。
4. 读取 /app/output/result.json 和实际文件。检查五步、行数守恒、行号、原值、组别、单位、图上标签、未决字段和任务中要求的所有分析。独立用原表或 SQL 对一组验算 n、sum/n、极值，允许浮点相对及绝对误差 1e-9。对照 points.json、报告和 PNG，注意字体缺字。若工单要求多响应，按响应分别用 --work 和 --out 指定独立子目录，再用可复跑脚本汇总到根 result.json。
5. 脚本只执行明确配置的描述分析。若要求回归、相关性、清洗前后分布、额外查询、其他文件名或复杂契约，在 /app/work 编写并实际运行补充脚本，随结果交付脚本与依赖版本，并记录输入哈希和变更。推断前检查独立性、重复测量、样本量、残差和方差，报告效应量及区间，多重比较说明校正方法。缺少依据时限定描述结论。原始格式需转换时保存转换代码、字段和单位换算表，保留原文件哈希。
6. 最后按实际契约逐字段复查和补齐 /app/output/result.json，保留 case_id、原始 output_contract、来源、计算依据、状态、限制与变更。补充结果必须来自本次可核验文件。若键名与内置字段冲突，先将运行清单保留到单独文件，再按工单重组。核对所有相对路径和内容哈希。脚本 complete 只代表配置内工作完成，未满足工单时降为 partial 并列缺口。无权限写出时直接说明故障。

## 工单字典

|键|格式和处理|
|---|---|
|version、question、basis|规则版本、问题、依据和定位。写明字典页或行、假设、重复与筛选理由。每次改规则递增版本|
|source、references|相对输入根的单一数据文件、可选附加依据文件路径数组。外部字典务必放入 references|
|value、unit、group|响应原列名、原单位、可选分组原列名。无组时省略 group。无量纲用 1。先核对量纲，脚本不自动换算|
|encoding、delimiter、header|文本默认 UTF-8 可带 BOM、逗号、首行列名。无表头时 header 给完整列名数组。JSON 用 keys 指定到等列记录数组的逐层键列表|
|table 或 sql|SQLite 二选一。建议显式 SELECT 原值和稳定键并 ORDER BY，记录查询全文，避免随机函数。输入需封存，无活动日志。SQL 约 30 秒进度超时|
|duplicates|keep 保留重复观测，只有证据表明重复入库时用 drop_exact 删除原始全行相同的后续行。若有唯一 ID，先辨别重复键和冲突|
|missing、bounds|去首尾空白后按字符串匹配，默认空串、NA、? 及实际 null。可选闭区间 [下限,上限]，null 表示单端无限。无字典依据省略 bounds|
|bind|原输出字段名到内置键的映射，可取 main_result、changes、sources、uncertainty、steps、mapping、versions、artifacts 或文件别名 raw、audit、cleaned、chart、report、code。支持字段名列表、name 对象列表、普通映射、properties、fields、required、required_fields、required_keys 常用形式。复杂结构需按上文适配，未知项保留 null 并列入 unresolved|

## 复核和恢复

- raw.json 保存读到的列和全行（SQL 为查询结果）。行号从首条数据记录 1 起。audit.json 依次判断完全重复、缺失、转换失败或非有限、越界，首个排除原因计数。保留数加各原因数应等于输入数。clean.csv 仅含行号、去空白的组和值。按原始 CSV 阅读，勿在表格软件中执行数据内容。
- stats.json 给出每组行号、样本数、算术均值、中位数、最小最大值和样本标准差。单例标准差为空。n≥4 按组使用 inclusive 四分位数，超出 Q1−1.5 IQR 或 Q3+1.5 IQR 标记并保留。chart.png 用水平线表示观测范围，圆点和竖线区分均值和中位数，适于看偏斜和范围，无置信含义。points.json 顺序为组、n、最小、最大、均值、中位数。report.md 引用同一统计表。
- 运行清单 result.json 每步更新。以 artifacts 中哈希吻合的文件为准。退出码 0 完成，2 部分，1 失败。查 steps 的错误类型与位置。缺材料时核对路径和权限，解析失败检查编码、列宽和 SQL，空样本复查审计表，缺绘图库先保留统计。勿放宽规则凑结果。修复后重跑原命令。
- work/checkpoint.json 校验输入、工单、规则、脚本、环境版本和各段产物 SHA-256。首个不符处起重算。--fresh 强制全算。每个案例独占可写工作区和专用输出目录，禁止并发写入或编辑运行中材料。失败时清除本工具失效的下游文件。硬中断后先重跑再交付。按原目录放回输入，用输出中的 run.py 和 plan.json 可复算。
- 适合能整体读入内存的静态、标量、有限数值表，最多绘制 60 组。二进制列、活动数据库、混合单位、复杂抽样和超大表先另行处理。缺字时配置已安装的对应字体并 --fresh。

## 独立示例与维护

使用 Python 3.10+ 和标准库 sqlite3，绘图依赖 PyPI matplotlib 3.6+。在作品根目录运行以下命令。平台优先使用预装依赖。

```sh
python -m pip install -r requirements.txt
python -B scripts/run.py --input examples --plan examples/plan.json --work work --out output
python -B scripts/check.py
```

原创示例输入 readings.txt 的 batch 为批次，sec 为秒。示意输出为 9 条保留 5 条，A 组均值 12 秒、B 组 10 秒。check.py 在临时目录生成独立合成数据，打印逐次检查 JSON，保留 lab- 前缀目录供排查。修改规则或脚本后重跑自测，检查版本、质量对照和恢复耗时。
