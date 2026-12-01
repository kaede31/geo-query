---
name: geo-query-config
description: 配置 Windows 工作区的 GEO 问数台，供用户保存 Winndoo 登录、管理常用项目、关联飞书项目名称或更换发布表连接。
---

# 问数台配置

从当前 Skill 文件向上定位含有 .geo-query/install.json 的安装工作区，在该工作区内运行 .geo-query/run.ps1 config。程序会用默认浏览器打开本机配置页。需要提供手动打开方式时，使用命令返回的本机网址。

用户在配置页保存 Winndoo 登录后即可查询 Winndoo。在「常用项目」中点击「添加项目」，搜索并勾选要加入的项目，再点击「加入项目」。需要读取发布数据时，在对应项目的「关联发布源」列打开选择框，搜索并选中发布表里的项目名。选中后会自动保存匹配。

用户要设置或更换飞书连接时，请用户在安装工作区的 Windows 终端中运行 `& .\.geo-query\run.ps1 config-feishu`，直接在终端提示中输入发布表链接和飞书应用凭据。
