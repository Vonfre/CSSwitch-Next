# CSSwitch Next

CSSwitch Next 在 macOS 和 Windows 上管理 Claude Science 的官方账号和第三方 API。在左侧栏切换模式，应用启动时会回到上次使用的模式。

- macOS 11+ 的 Apple Silicon / Intel 安装包内置 Python 与所需加密依赖，无需自行安装 Python 或 pip；下载与芯片匹配的版本。
- 官方订阅支持免重启推理切换、自动接管和指定优先消耗账号。
- 自行添加 API 提供商，管理连接和密钥。
- 自动获取 API 可选模型，一次配置 Fable、Opus、Sonnet、Haiku 四个对话模型，每个独立选择连接方式并测试；同一档位的新旧版本共用设置。
- 第三方模式的聊天框及默认、子代理、审阅选择器显示四个配置档位：「Fable / Opus / Sonnet / Haiku → API 模型」，兼容本机旧版 Science。
- 官方账号模式管理订阅并打开官方 Science。第三方 API 模式管理提供商、模型映射及 MCP。两种模式沿用本机对话记录。
- 默认在进入官方账号模式时检查一次网络环境，可在环境检测页关闭。DNS 和 WebRTC 支持手动检查。[检测范围和数据来源](docs/ENVIRONMENT.md)
- 在「设置 → SSH 批量审批」勾选主机，一次允许或撤销远程命令授权。
- 「本地文件打开」是两种模式共用的设置。开启后，从 CSSwitch 打开对应的 Science 页面，可在会话的文件菜单直接打开仍保存在本机的文件。
- macOS / Windows 原生订阅账号管理：官方授权、加密存储、切换真实登录账号及删除非当前账号；切换会重启 Science，保留本地会话并支持手动 Resume；[使用方式与验证边界](docs/SUBSCRIPTIONS.md)。
- 支持 Anthropic Messages、OpenAI Chat Completions 和 OpenAI Responses。
- 订阅账号卡片显示官方 5 小时 / 一周剩余额度、重置与更新时间，启动时查询一次，之后手动刷新，支持失效授权提示。
- 从侧栏的「本机会话」按项目或时间浏览 Science 记录，进入全窗口阅读、搜索和导出。通过独立的「团队会话库」入口浏览共享项目和版本。
- 从本地及 GitHub 发现 Skills，批量安装、启停和卸载，多文件 / 多技能 ZIP 导入，检查并更新已管理的技能。
- 查看运行日志。
- 分组设置页支持跟随系统的深浅外观，以及系统默认、苹方、Helvetica、宋体四种界面字体。
- 在设置中检查 Science 的实际启动版本、应用包版本、运行资源和连接器依赖，导出不含密钥及本机路径的检查报告。
- 启动时显示真实阶段及等待时间；再次打开已运行的 Science 直接复用服务。
- 管理本地与远程 MCP，支持预设、筛选和标准 JSON 导入，接入 Science 的 24 个本机科研连接器。
- 第三方模式使用本机 MCP，PubMed、ChEMBL、bioRxiv、Clinical Trials 使用本地版本，科研工具调用无需 Claude 托管 MCP 登录。
- 第三方 API 模式提供 Science 页面汉化，支持本地词库、Edge 自动翻译和 AI 自动翻译。官方账号模式使用 Science 原有的界面语言。
- 在应用内检查、下载并安装更新。

[下载 macOS / Windows 安装包](https://github.com/Vonfre/CSSwitch-Next/releases/latest)

[跨平台功能与发布](docs/CROSS-PLATFORM.md) · [Windows 安装与构建](docs/WINDOWS.md) · [管理工作空间使用说明](docs/MANAGEMENT.md) · [汉化与翻译方式](docs/TRANSLATION.md)

[本机优化与后续规划（Science 0.1.67）](docs/ROADMAP-0.9.md)

[团队会话库：按项目、分支和版本预览文件目录，导入 Claude Science 阅读完整会话](docs/TEAM-SFTP.md)
