---
name: geo-query-report
description: 为具体 GEO 项目按已有 HTML 模板生成本机发布分析或效果分析报告。适用于用户明确要求报告、汇报页面或按模板输出。
---

# 问数台报告

从当前 Skill 文件向上定位含有 .geo-query/install.json 的安装工作区，在该工作区内使用 .geo-query/run.ps1。先运行 status --open。程序打开配置页时，等待用户在页面保存 Winndoo 登录信息。

确认报告类型、Winndoo 项目和日期范围。报告类型为 publication（发布分析）或 effect（效果分析）。对话已确定项目时沿用该项目。用户未指定项目时用 projects --favorites 查看常用项目，结果为空时再用 projects。只有一个候选时使用该项目，有多个候选时请用户选择。

日期使用 YYYY-MM-DD，包含起止两天。「上周」按用户当前时区的上一自然周计算，从周一到周日。无法确定范围时先询问。

运行 report 并传入 --type、--project、--from、--to。默认模板位于工作区的 templates/publication.html 或 templates/effect.html。用户已提供并放入工作区的模板可以通过 --template 指定。模板需要跨数据源时使用 --source both，按模板需要选择回答和信源明细。

返回生成的 HTML 文件路径与覆盖范围。返回 feishu_required 时，请用户在安装工作区的 Windows 终端中运行 `& .\.geo-query\run.ps1 config-feishu`。返回 mapping_required 时，运行 config 打开配置页并请用户在「常用项目」的「关联发布源」列选择对应的项目名称。模板或字段缺失时说明对应条件。报告内容使用查询返回的真实数据。
