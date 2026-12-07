# GEO 问数台

面向 GEO 运营的 Windows 和 macOS 本机工具。在 AI 对话中查询 Winndoo 项目、读取飞书发布记录，并按模板生成可以在本机打开的 HTML 报告。

## 安装到工作区

在目标工作区，把同一个 [GitHub 仓库链接](https://github.com/kaede31/geo-query) 交给 Codex，并说「把 GEO 问数台安装到当前工作区，并打开配置台」。安装和更新使用同一个源码安装器。

| 客户端 | 工作区 Skill 位置 |
| --- | --- |
| Codex | .agents/skills |
| WorkBuddy | .workbuddy/skills |
| 豆包工作 | 通过 `--project-skill-path` 指定当前客户端已经验证会加载的项目内 Skill 目录 |

豆包工作需要客户端支持项目级 Skill 发现。三个入口在普通本机任务选择器中的表现以相应客户端版本的实测为准。

助手在目标工作区执行安装命令。`uv` 自动准备 Python 3.12 和项目依赖。缺少 `uv` 时由助手按 [官方说明](https://docs.astral.sh/uv/getting-started/installation/) 准备。

~~~text
curl --fail --location --create-dirs --header "Accept: application/vnd.github.raw+json" --header "Cache-Control: no-cache" --output .geo-query/install.py "https://api.github.com/repos/kaede31/geo-query/contents/install.py?ref=main"
uv run --no-project .geo-query/install.py --workspace . --client Codex
~~~

WorkBuddy 桌面端使用 `--client WorkBuddy`。使用 WorkBuddy Code CLI 时，可以加上 `--project-skill-path .codebuddy/skills`。豆包工作使用 `--client Doubao`，并通过 `--project-skill-path` 指定该客户端已验证的项目级 Skill 目录，路径相对于工作区。

安装器从 GitHub 下载当前提交对应的项目源码，安装到目标工作区并登记提交编号。在目标工作区运行 `uv run --no-project .geo-query/run.py config` 打开配置台。更新时在同一个工作区再次执行上面的安装流程。

在识别当前工作区 Skill 的客户端中，可分别调用这三个入口。Codex 使用 GEO 问数台、问数台配置、问数台报告的显示名称。其他客户端的界面可能显示相应标识 geo-query、geo-query-config 或 geo-query-report。

- **GEO 问数台** 查询和分析数据，也可以按自然语言要求打开配置或生成报告。
- **问数台配置** 打开本机配置页。
- **问数台报告** 按项目、日期和模板生成 HTML 文件。

## 连接数据

首次在对话调用问数台时会打开配置页。填写 Winndoo 登录邮箱和密码，点击「保存并连接」。登录信息由程序在本机加密保存，访问令牌到期时自动重新登录。Winndoo 连通后即可查询项目。

在配置页的「飞书发布表」中保存或更换飞书连接。飞书链接和 App ID 已预设，需要更换时可填入新值。App Secret 请向开发者获取。Windows 使用系统保护功能加密应用凭据，macOS 使用钥匙串保护加密密钥。运行 `uv run --no-project .geo-query/run.py save-feishu-default` 可将当前连接设为此系统用户的默认配置。

打开目标数据表时复制的 HTTPS 链接可以直接定位到该表。保存连接时，程序自动识别项目名称、链接、发布时间及可用的可选字段。飞书应用需有目标数据表的读取权限以及读取字段和查询记录所需的 API 权限。通过多维表格链接定位数据表时还需列出数据表的 API 权限。知识库链接需要应用有相应节点读取权限。

在「常用项目」点击「添加项目」，按名称或编号搜索 Winndoo 项目，勾选后点击「加入项目」。需要查询发布数据时，在该项目所在行点击「关联发布源」列的选择框，搜索并选中发布表里的项目名。程序会自动保存匹配，选择框会显示已匹配的名称。对话查询使用已配置的飞书凭据所获准的读取范围。

飞书项目名单按发布表和连接缓存在本机。以上海时间零点为日界线，当天首次打开配置台或项目选择框时更新一次。已有名单可在更新期间继续搜索，更换飞书连接或数据表后会读取对应的名单。

## 本机命令

~~~text
uv run --no-project .geo-query/run.py config
uv run --no-project .geo-query/run.py projects
uv run --no-project .geo-query/run.py projects --favorites
uv run --no-project .geo-query/run.py query --help
uv run --no-project .geo-query/run.py report --help
~~~

查询接受 Winndoo 项目编号或完整名称以及闭区间日期。通过 --source 选择 winndoo、feishu 或 both。Winndoo 的 --detail 支持 tasks、answers、sources 和 all，并可按平台及提问筛选。飞书结果按已保存的项目名称和日期读取带有效发布链接的记录。需要保留完整明细时，使用 --output 保存工作区内的 JSON 文件。

## GEO发布分析报告

在 Codex 的对话输入框输入 `$geo-query-report 帮我生成「项目名称」的 GEO发布分析报告。` 本机命令如下。

~~~text
uv run --no-project .geo-query/run.py report --type content-tracking-report --project "项目全名"
~~~

省略日期时，报告查询截至最新有记录的监测日的最近 30 天，默认显示最近 7 天，可切换最近 15 天和最近一个月。指定日期时，追加 `--from YYYY-MM-DD --to YYYY-MM-DD`。

配置页的「使用指南」中也可以查看调用示例。

发布资产按截至周期结束日的有效发布链接去重。引用匹配使用同注册根域名和至少 80% 的标题相似度，取各平台每天最后一轮有结果的监测。

## 自定义 HTML 报告模板

将发布分析和效果分析的 HTML 模板分别放到 templates/publication.html 和 templates/effect.html，也可以用 --template 指定工作区内的模板。报告程序用 Jinja 渲染 HTML 并提供 report 变量，包含 project、from、to、sources、title 和 generated_at。前端图表可使用 {{ report | tojson }} 获取结构化数据。

发布分析默认读取飞书发布记录，效果分析默认读取 Winndoo 任务、回答和信源。跨来源模板可指定 --source both，并按需要选择 Winndoo 明细。生成的报告默认保存到工作区的 outputs 目录。
