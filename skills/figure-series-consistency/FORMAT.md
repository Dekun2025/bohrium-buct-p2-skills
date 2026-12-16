# 局部编辑脚本

Python 3.10+ 标准库可用 `python scripts/series.py plan.json build --svg-only`。默认另需 requirements.txt 中的 resvg-py（本地 0.5.0），若未安装也可用已有 CairoSVG 与系统 Cairo。资源受限时只导出 SVG，再用案例提供的渲染器生成 PNG。不要在运行环境盲装软件。目标目录必须不存在，错误退出后的残留目录不能交付。

以下片段只说明中间格式，不规定平台字段。先将可信副本整理为自包含 SVG，展开 use、CSS、缩放和继承冲突。用唯一 id 标记待改的 text、path 等；先按原稿独立填写 data-key 作为对象阶段校验，再按案例填计划。每个图标槽保留原 transform，内部只放可整体替换的基本形状。标签、锚点、箭头、连线和锁区均放在槽外。例如：

    <g id="p1" data-slot="icon" data-key="A.start" transform="translate(80 60)"><circle r="9"/></g>
    <text id="t1" x="80" y="100" text-anchor="middle">A</text>

series.json 示例，实际按许可填写，数值属性用字符串，图标坐标相对槽原点。每个键指向一件资产，可多键共享同一资产。allowed 是经审核的对象阶段键，许可如另限特定图或实例须在建表时拆键并人工核对。

    {
      "reference":"reference.svg, approved revision 2",
      "mapping":{"A.start":{"object":"A","stage":"start","asset":"ring"}},
      "assets":{"ring":{"source":"symbols.svg#ring","permission":"reuse unchanged within this series","allowed":["A.start"],
        "parts":[["circle",{"r":"9","fill":"none","stroke":"#183D50","stroke-width":"2"}]]}},
      "styles":{"label":{"font-family":"Arial","font-size":"14","fill":"#183D50"}}
    }

plan.json 示例，路径相对计划文件。sha256 用 hashlib.sha256(Path(...).read_bytes()).hexdigest() 对已确认的标注副本取值，另保留原始文件与标注前后差异。counts 从案例独立录入，不能只对槽自动求和。每个样式目标只指定一套合并好的样式。

    {
      "series":"series.json",
      "figures":{"panel1":{"source":"annotated.svg","sha256":"替换为实际摘要",
        "slots":{"p1":"A.start"},"counts":{"A.start":1},"styles":{"label":["t1"]}}}
    }

构建目录含每图同名 SVG 和可选 PNG、可直接作为下次 series 输入的 series.json、记录逐图槽位和摘要的 audit.json。替换时更新相应图的 source、摘要和实例清单，其他图保持不变。脚本不判断语义、授权真伪或物理尺寸。只接受简单 svg、g、defs、marker、title、desc、text、tspan 与基本图元，支持本地 url(#id) 标记。报错时检查 ID 唯一性、素材范围、文件版本、计数和渲染依赖，不要通过放宽锁定约束消除错误。
