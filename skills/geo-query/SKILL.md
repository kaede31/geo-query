---
name: geo-query
description: 在 GEO 问数台查询和分析 Winndoo 项目数据、飞书发布记录，或打开项目配置、生成发布分析和效果分析报告。适用于用户在当前 Windows 工作区询问具体 GEO 项目、平台、日期、回答、信源或发布链接。
---

# GEO 问数台

从当前 Skill 文件向上定位含有 .geo-query/install.json 的安装工作区。在该工作区内运行 .geo-query/run.ps1，所有查询和报告共用该工作区的本机配置。若找不到安装文件，按仓库 README 的工作区安装说明处理。

- 用户要打开设置、修改 Winndoo 连接或管理常用项目时，运行 run.ps1 config。用户要设置飞书连接时，请用户在安装工作区的 Windows 终端中运行 `& .\.geo-query\run.ps1 config-feishu` 并按提示输入。
- 用户要查询或分析时，先运行 run.ps1 status --open。返回 configuration_required 时，告诉用户在已打开的配置页保存 Winndoo 登录信息。账号和密码由用户在本机配置页填写。
- 对话已确定项目时，沿用该项目。用户未指定具体项目时，用 run.ps1 projects --favorites 查询常用项目，结果为空时再用 run.ps1 projects 查询可访问的项目。只有一个候选项目时使用该项目，有多个候选时请用户选择。用户点名的项目可以直接查询。遇到同名项目时用项目编号区分。
- 将用户给出的日期范围写成 YYYY-MM-DD 的起止日期，两端都计入。「上周」按用户当前时区的上一自然周计算，从周一到周日。查询需要日期且用户没有给出可确定的时间范围时，先询问。
- 运行 run.ps1 query，传入 --project、--from、--to。回答和信源按需指定 --detail answers、sources 或 all，统计任务可使用默认的 tasks。用 --platform 指定 Winndoo 平台。涉及飞书发布记录时指定 --source feishu，用户需要跨来源核对时使用 both。
- 用户要求「GEO发布分析报告」或「内容追踪报告」时，运行 `& .\.geo-query\run.ps1 report --type content-tracking-report --project '项目全名'`。只有用户指定日期时才传入 --from 和 --to。默认显示最近 7 天，可切换最近 15 天和最近一个月。
- 用户指定其他报告模板时运行 run.ps1 report，传入项目、日期及 --type publication 或 effect。工作区有不同路径的真实模板时用 --template 指定。

答复注明查询项目、起止日期和数据来源。区分接口错误、空结果、缺少回答、发布字段缺失和模板缺失。飞书的 record_count 统计期内具有可读链接和发布时间的记录行数。Winndoo 的 coverage 表示实际读取的日期和平台。使用 is_adopted 时如实保留接口的未知值。

飞书查询返回 feishu_required 时，请用户在工作区的 Windows 终端中运行 config-feishu。返回 mapping_required 时，运行 run.ps1 config 并请用户在「常用项目」的「关联发布源」列选择对应的项目名称。保留用户原来的项目和日期条件。

大量记录可用 --output 把结果保存到当前工作区，再读取所需数据。每个查询命令可用 --help 查看参数。
