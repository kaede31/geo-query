---
name: geo-query-report
description: 为具体 GEO 项目生成 GEO发布分析报告，或按工作区模板生成发布分析和效果分析报告。适用于用户要求生成项目报告、汇报页面或按模板输出。
---

# 问数台报告

从当前 Skill 文件向上定位含有 `.geo-query/run.py` 的安装工作区，在该工作区内通过 `uv run --no-project .geo-query/run.py` 运行问数台命令。先运行 `status --open`。程序打开配置页时，等待用户在页面保存 Winndoo 登录信息。

确认 Winndoo 项目。对话已确定项目时沿用该项目。用户未指定项目时用 projects --favorites 查看常用项目，结果为空时再用 projects。只有一个候选时使用该项目，有多个候选时请用户选择。多个指定项目分别生成报告。

用户说「帮我生成某个项目的 GEO发布分析报告」或指定「内容追踪报告」模板时，在安装工作区运行下方命令。

~~~text
uv run --no-project .geo-query/run.py report --type content-tracking-report --project "项目全名"
~~~

省略日期时直接使用默认周期，报告带上截至最新有记录的监测日的最近 30 天数据，打开时显示最近 7 天。页面可切换最近 7 天、最近 15 天和最近一个月。用户指定具体周期时，在同一命令传入 `--from` 和 `--to`。日期使用 YYYY-MM-DD，起止两天均计入。「上周」按用户当前时区的上一自然周计算，从周一到周日。

指定工作区模板时，按用途使用 `--type publication` 或 `--type effect`，并传入项目和起止日期。默认模板位于工作区的 templates/publication.html 或 templates/effect.html。用户已提供并放入工作区的模板可通过 `--template` 指定。跨来源模板使用 `--source both`，按模板需要选择回答和信源明细。无法确定所指定周期时询问起止日期。

返回可点击的报告链接、打开时显示的日期和监测覆盖范围。报告内容使用查询返回的真实数据。返回 feishu_required 时，运行 config 打开配置页并请用户在「飞书发布表」中保存连接。返回 mapping_required 时，运行 config 打开配置页并请用户在「常用项目」的「关联发布源」列选择对应的项目名称。模板或字段缺失时说明对应条件。
