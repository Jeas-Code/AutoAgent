# AutoAgent

AutoAgent 是一个以 Hermes Agent 为运行核心、以飞书为当前入口的个人 AI 助手项目。它支持灵活切换 OpenAI 兼容模型，并为后续接入本地知识库、任务调度、电脑操作、在线会议以及钉钉/企微等平台预留扩展空间。

## 当前状态

第一阶段已经完成：

- 飞书自建应用通过 WebSocket 与 Hermes Gateway 连接。
- 飞书私聊配对及消息回复已验证成功。
- 当前模型为 `deepseek-v4-pro`，provider 为 `deepseek`。
- 支持从 CC Switch 安全迁移 DeepSeek 配置。
- 支持 DeepSeek 官方 API、TokenFree 和本地 Ollama 配置脚本。
- Hermes 私密运行目录已迁移到项目根目录下的 `hermes/`。

> `hermes/` 包含 API Key、飞书密钥、会话、日志、数据库、虚拟环境和 Hermes 上游源码，因此被 Git 完全忽略，不会上传到 GitHub。

### 为什么不提交 `hermes/`

`hermes/` 是本机运行状态，不是可分发源码，其中包含真实凭据、私聊记录、会话数据库、日志、缓存、虚拟环境和嵌套的 Hermes 上游 Git 仓库。直接提交不仅会泄露隐私，还会使仓库额外增加数百 MB。项目通过 `.env.example`、`config.example.yaml` 和管理脚本提供可复现配置；如需固定 Hermes 版本，应记录上游 commit 或使用 Git submodule，而不是提交整个运行目录。

## 目录结构

```text
PersonalAssistant/
├─ hermes/                         # 本机私密运行目录，不进入 Git
│  ├─ .env                         # 飞书与模型凭据
│  ├─ config.yaml                  # Hermes 当前配置
│  └─ hermes-agent/                # Hermes Agent 源码与 venv
├─ activate_ccswitch_deepseek.py   # 从 CC Switch 迁移 DeepSeek 配置
├─ configure_deepseek.py           # 安全配置 DeepSeek 官方 API
├─ configure_tokenfree.py          # 安全配置 TokenFree
├─ verify_tokenfree.py             # 脱敏检查 TokenFree 模型
├─ inspect_ccswitch_db.py          # 脱敏检查 CC Switch provider
├─ set_feishu_home.py              # 自动设置唯一 Feishu 私聊为主页频道
├─ start_gateway.ps1               # 启动飞书网关
├─ stop_gateway.ps1                # 停止飞书网关
├─ status_gateway.ps1              # 查看飞书网关状态
├─ .env.example                    # 环境变量示例
└─ config.example.yaml             # Hermes 配置示例
```

## 日常使用

在 PowerShell 中进入项目根目录：

```powershell
cd C:\Programs\PersonalAssistant
```

查看网关状态：

```powershell
.\status_gateway.ps1
```

启动飞书网关：

```powershell
.\start_gateway.ps1
```

启动脚本以前台方式运行；需要保持该 PowerShell 窗口开启。停止网关可在另一个窗口执行：

```powershell
.\stop_gateway.ps1
```

## 模型配置

### 使用 CC Switch 中的 DeepSeek

脚本会读取 CC Switch 的 Hermes/DeepSeek provider，先发送最小验证请求，成功后才备份并更新本项目的 Hermes 配置。密钥不会打印到控制台。

```powershell
.\hermes\hermes-agent\venv\Scripts\python.exe .\activate_ccswitch_deepseek.py
```

### 使用 DeepSeek 官方 API

运行安全输入脚本，在提示中输入 API Key。输入不会回显：

```powershell
.\run_configure_deepseek.ps1
```

### 使用 TokenFree

```powershell
.\hermes\hermes-agent\venv\Scripts\python.exe .\configure_tokenfree.py
```

TokenFree 的模型池可能动态变化，可先只读取模型列表：

```powershell
.\hermes\hermes-agent\venv\Scripts\python.exe .\verify_tokenfree.py --list-only
```

修改模型配置后，重启 Gateway 才会应用到飞书回复。

## Feishu 主页频道

Hermes 使用主页频道接收定时任务结果和跨平台消息。模型切换不会设置该字段；如果未配置，新的飞书会话会提示 `No home channel is set for Feishu`。

当机器人只发现一个 Feishu 私聊时，可自动设置：

```powershell
.\hermes\hermes-agent\venv\Scripts\python.exe .\set_feishu_home.py
.\stop_gateway.ps1
.\start_gateway.ps1
```

如果存在多个飞书私聊或群聊，请在希望接收主动消息的会话中发送 `/sethome`，Hermes 会保存准确的 chat ID。

## 已落地功能使用方法

### 定时任务

在飞书对话里用自然语言下达，例如：

```
每天早上 8 点帮我检查一下桌面有没有新的 .xlsx 文件，有的话告诉我文件名
每隔 30 分钟截一张全屏图保存到 D:\截图存档
```

Hermes 的 `cronjob` 工具会把任务写入内部调度器；结果通过飞书主页频道主动推送给你。

### 发送文件到飞书

让小鱼儿把本机文件发给你本人或者某个群聊：

```
把 C:\Users\me\桌面\报表.xlsx 发给我
把 D:\截图存档\screenshot-1234.png 发到 智能体测试 这个群
```

Hermes 会自动把 `MEDIA:<文件路径>` 转成飞书原生文件消息上传并投递。  
跨会话主动发送（如定时任务结果中附带文件）使用 `send_message` 工具，格式：

```
send_message(target="feishu:oc_<群ID>", text="...", media=["/path/to/file"])
```

### 浏览器操作

直接用对话描述任务，agent-browser 0.25.5 已安装，Chrome 已就绪，无需额外配置：

```
打开 https://feishu.cn 截个图
帮我在淘宝上搜索"机械键盘"，把第一个结果的标题和价格告诉我
```

### Windows 桌面控制

通过 `desktop` MCP 服务提供以下工具（Hermes 工具名前缀 `mcp_desktop_`）：

| 工具 | 说明 |
|------|------|
| `screen_info` | 屏幕分辨率 + 鼠标当前位置 |
| `screenshot` | 截图，返回文件路径（可直接用 MEDIA 标签发飞书）及缩略图 |
| `list_windows` | 枚举所有可见窗口 |
| `focus_window` | 按标题子串聚焦窗口 |
| `click` | 点击屏幕坐标，支持单击 / 双击 / 右键 |
| `move_mouse` | 移动鼠标（用于触发悬停菜单） |
| `scroll` | 鼠标滚轮 |
| `type_text` | 输入 ASCII 文本 |
| `paste_text` | 粘贴中文或富文本（剪贴板 + Ctrl+V） |
| `press_keys` | 快捷键，例如 `ctrl+s`、`alt+tab` |
| `open_app` | 启动白名单内的程序（默认：Excel、Chrome、飞书等） |
| `get_clipboard` | 读取剪贴板文本 |

调用示例（直接对话）：

```
截一张当前屏幕的图，发给我看看
帮我打开 Excel，把 D:\data.csv 的前5行数据复制出来
```

若要放行白名单外的程序，在 `hermes/.env` 里加：

```
DESKTOP_ALLOWED_APPS=notepad,chrome,your_app.exe
```

**注意**：桌面控制会直接操作本机鼠标键盘。执行前确认屏幕上没有重要的未保存内容；鼠标甩到屏幕左上角可紧急中断 pyautogui。

## 新设备部署

1. 克隆本仓库：

   ```powershell
   git clone https://github.com/Jeas-Code/AutoAgent.git
   cd AutoAgent
   ```

2. 按 [Hermes Agent 上游项目](https://github.com/NousResearch/hermes-agent) 的说明，将 Hermes 安装到 `hermes\hermes-agent`。
3. 将 `.env.example` 复制为 `hermes\.env`，填写自己的凭据。
4. 将 `config.example.yaml` 复制为 `hermes\config.yaml`，按需修改模型。
5. 在飞书开放平台创建企业自建应用，启用机器人能力和长连接事件订阅。
6. 运行 `start_gateway.ps1`，首次私聊时按机器人提示完成配对。

不要复制或提交其他设备的真实 `.env`、`config.yaml`、备份、日志或会话数据库。

## 安全原则

- API Key 和飞书 App Secret 只能保存在本机 `hermes/.env` 或 Hermes 私有配置中。
- 不要把密钥粘贴到 Issue、聊天截图、README 或 Git 提交中。
- 提交前运行 `git status --short`，确认 `hermes/` 没有出现在待提交列表。
- 如果密钥曾被公开，应立即在相应平台撤销并重新生成。
- 自动操作电脑、浏览器、文件发送和群消息等高权限能力应采用最小权限和人工确认机制。

## 路线图

- [x] 飞书机器人建立、配对和稳定对话
- [x] DeepSeek/TokenFree/Ollama 模型切换基础
- [x] Hermes 运行目录项目化与安全隔离
- [x] 定时任务和结果主动推送（`cron_mode: approve`，cronjob 工具已启用）
- [x] 处理后文件发送到个人或群聊（MEDIA 标签 + send_message 工具）
- [x] 浏览器操作（agent-browser 0.25.5 + 本机 Chrome，无需额外配置）
- [x] Windows 桌面软件操作（desktop MCP server，见 `hermes/tools/desktop_control/`）
- [ ] 飞书云文档检索与权限同步（代码已就绪，待走 OAuth 拿 user token）
- [ ] 飞书聊天记录检索（代码已就绪，待走 OAuth 拿 user token）
- [x] `C:\Programs`、`C:\智周` 本地知识库索引（关键词 + 语义向量检索已上线）
- [ ] 飞书会议接入、会议问答和任务提取
- [ ] 钉钉、企微和微信适配器

## 许可证

本仓库使用 [MIT License](LICENSE)。Hermes Agent 及其他依赖遵循各自上游许可证。
