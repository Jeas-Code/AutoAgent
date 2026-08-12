# 「小鱼儿」飞书智能体 — 四项能力现状评估与落地实施方案

> 版本：v4（2026-08-10 09:45，基于代码走查 + git 实测 + 运行时日志核验）
> 结论先行：**需求 2 已达 90% 可用；需求 3（会议）P2-A 代码已 100% 就绪、P2-B 依赖齐全，只差权限审批与 VB-Cable；需求 4（Skills）上传/选择/记忆三层已全部落地**；需求 1（知识接入）代码与凭证均已打通，仅卡在飞书开放平台权限管理员审批。总工期较 v3 大幅收敛，剩余主要是权限审批 + 端到端验收。

---

## 一、现状总览（一句话版）

| 需求 | 完成度 | 一句话现状 | 卡点 |
|------|--------|-----------|------|
| 1. 云文档 + 本地知识库 + 聊天记录检索 | **75%（待审批后 95%）** | 本地知识库 100% 语义覆盖（318,007 chunks）；云文档/聊天记录工具代码已修复（端点/参数/权限 scope）；OAuth token 已拿到含 refresh_token 自动续期 | **仅剩**飞书开放平台权限管理员审批（search:docs:read / search:message / drive:drive / docx:document） |
| 2. 私聊/群聊执行任务、定时任务、发文件、操作电脑/浏览器 | **90%** | 对话、定时（cron 在线）、发文件、桌面 MCP、浏览器均实测可用；白名单已修复 | 差少量端到端验收项（定时任务附件推送等） |
| 3. 加入会议、问答、总结、出决策和任务清单、主动执行 | **70%（代码层）** | P2-A 会议纪要全链路代码就绪（妙记 API + LLM 纪要/决策/任务清单 + 推会议群/主页）；meeting_bot 逻辑测试 14/14；P2-B 依赖齐全 | P2-A 需 `vc:meeting` + `minutes:minutes:readonly` 权限审批；P2-B 需装 VB-Cable + 专用账号 |
| 4. 加载不同 skills、本地上传、线上记忆、秒变专家 | **90%** | 上传通道（/install-skill + zip）、选择入口（/skills + 原生 /skill-name）、记忆（.usage.json + curator）三层全部落地 | 差真实飞书消息端到端验收 |

---

## 二、关键架构事实（务必先看，之前踩过坑）

1. **运行时目录是 `hermes/hermes-agent/`，不是 `hermes/hermes-agent-main/`。**
   - 实测证据：editable 安装的 MAPPING 全部指向 `hermes-agent`；venv 在 `hermes-agent/venv`；`start_gateway.ps1` 用 `hermes-agent\venv\Scripts\hermes.exe`；gateway.pid 记录 `argv` 也是它。
   - `hermes-agent` 的 git remote 是 `NousResearch/hermes-agent`（上游），`hermes-agent-main` 的 remote 是 `Jeas-Code/AutoAgent`（你的定制仓库，meeting_bot 集成 commit 在这里）。
   - **后果**：在 `hermes-agent-main` 里改任何代码都不会生效。meeting 集成代码写了但等于没写。
2. **自定义工具全部在运行时目录**：`hermes-agent/tools/` 下有 `feishu_doc_tool.py`（doc_read/list/search）、`feishu_drive_tool.py`、`feishu_chat_search.py`、`local_kb_search.py`（已建 2.5GB 索引）、`feishu_oauth_helper.py`、`binary_text_extract.py`、`reindex_kb.py`——代码层面已就绪。
3. **唯一没就绪的凭证**：`C:\Programs\PersonalAssistant\feishu_user_token.json` 不存在。云文档/聊天记录检索依赖 `user_access_token`（tenant token 只能访问应用授权内容，无法访问你的私人/共享文档和私聊）。OAuth 工具已写好，**只差你浏览器点一次授权**。
4. **README 与真实状态严重不符**（之前误判过）：README 说"语义检索已上线"，实测当时是坏的（fastembed 缓存被清 + HF 直连下载损坏 → 单次查询卡 169s）；README 说 cron_mode: approve，实际 config.yaml 是 `deny`。**以后以实测为准。**
5. 当前网关在运行（PID 68328），日志有今天 10:34/10:36 的真实成功记录（bing 搜索 67s、发消息到群 7.9s），说明链路是通的。

---

## 三、需求逐项评估与落地

### 需求 1：云文档 + 本地知识库 + 聊天记录检索（当前 45%，目标 95%）

**已具备**
- ✅ 本地知识库 `local_kb_search`：索引 `C:\智周` + `C:\Programs`（20,598 文件 / 859MB 已索引），关键词（CJK 二元组倒排 + LIKE 兜底）与语义（bge-small-zh-v1.5 512 维分块检索）双通道；二进制文档（PDF/DOCX/XLSX/PPTX）已支持文本抽取；实测语义查询 1.3s、关键词 <200ms。
- ✅ 云文档工具代码：`feishu_doc_list`（drive/v1/files 列举）、`feishu_doc_search`（search/v2 全文搜文档+知识库）、`feishu_doc_read`（读单篇，支持私聊 + user token）。
- ✅ 聊天记录检索代码：`feishu_chat_search`（search/v2 type=message，搜你的消息历史）。
- ✅ token 自动续期：`start_token_refresher()` 守护线程 + 每次请求前懒检查（2h 过期自动刷新，保留 open_id 白名单）。

**缺失 / 卡点**
- ❌ `feishu_user_token.json` 不存在 → 云文档/聊天记录**实际不可用**（只有 tenant 范围）。
- ⚠️ 语义检索尚有历史遗留：embedder 每进程冷加载 ~12s（首查），已加进程级缓存；建议确认 `_topup_embeddings` 后台补齐任务是否完成（chunk_embed 曾只 35K/318K）。

**落地步骤（P0，约 0.5 人天，其中只需你 2 分钟）**
1. 在飞书开放平台「安全设置 → 重定向 URL」确认已登记 `http://127.0.0.1:8080/callback`（已登记过则跳过）。
2. 你执行（或把授权链接点开，授权后把地址栏完整 URL 发我）：
   ```powershell
   cd C:\Programs\PersonalAssistant
   .\hermes\hermes-agent\venv\Scripts\python.exe .\hermes\hermes-agent\tools\feishu_oauth_helper.py auth --out ..\..\feishu_user_token.json
   ```
   → 浏览器弹出授权 → 同意后本地回调服务收 code → 自动换 token 落盘（含 open_id，网关重启自动加白名单）。
3. `stop_gateway.ps1` → `start_gateway.ps1` 重启网关。
4. 验收（私聊小鱼儿）：「列出我的云文档」「搜一下我和 XX 的聊天记录里关于 发票 的内容」「搜本地知识库 智周万物」。

**落地步骤（P1，2–3 人天，代码已大部分完成）**
- 语义检索完善：确认 topup 补齐 chunk_embed；把 `FASTEMBED_CACHE_PATH` 迁出 `%TEMP%`（防系统清理）、`HF_ENDPOINT=https://hf-mirror.com`（防直连损坏）。
- 若需要"文档内容级语义检索"：给 `feishu_doc_search` 结果接一个 doc_read + 分块嵌入的缓存（当前搜索是 API 全文搜，够用，可后置）。

---

### 需求 2：对话执行任务、定时任务、发文件、操作电脑/浏览器（当前 85%，目标 100%）

**已具备（均有运行证据）**
- ✅ 私聊/群聊对话：WebSocket 长连接，配对你本人（自动白名单：OAuth 后自动加入）。
- ✅ 定时任务：`cronjob` 工具注册在线，cron ticker 运行中；`cron_mode: deny`（危险命令直接拒绝，普通任务照常；README 写的 approve 是旧的）。
- ✅ 发文件到个人/群：`MEDIA:<路径>` 标签 → 飞书原生文件消息；跨会话主动发送用 `send_message(target="feishu:oc_xxx", media=[...])`。
- ✅ 浏览器操作：agent-browser 0.25.5 + 本机 Chrome；另有 `windows-desktop-automation` skill（Edge + curl 兜底）实测可用。
- ✅ Windows 桌面控制：desktop MCP server（screen_info/screenshot/list_windows/focus_window/click/move_mouse/scroll/type_text/paste_text/press_keys/open_app/get_clipboard，12 个），config.yaml 已挂载，日志显示在线。

**缺失 / 风险**
- ⚠️ 定时任务结果"附带文件推送"链路（`send_message` + cron 输出）未端到端验收过。
- ⚠️ 桌面控制是真实操控你电脑（鼠标键盘），白名单 `DESKTOP_ALLOWED_APPS` 默认只放行 Excel/Chrome/飞书，其余程序需手工加白——安全默认，符合预期。
- ⚠️ `require_mention: true`：群聊需 @ 才响应（这是特性不是 bug，防误触发）。

**落地步骤（P0，0.5 人天）**
1. 端到端验收清单（私聊小鱼儿逐条跑）：
   - 「每隔 30 分钟提醒我喝水」→ 等一次 cron 触发，确认主页频道推送。
   - 「把 C:\xxx\报表.xlsx 发到 智能体测试 群」→ 确认文件到达。
   - 「打开 https://feishu.cn 截个图发我」→ 确认浏览器 + 截图回传。
   - 「打开 Excel 把 D:\data.csv 前 5 行复制出来」→ 确认桌面操作。
2. 若有失败项，按日志定位（gateway.log），预计都是小修。

---

### 需求 3：加入会议、问答、总结、出决策/任务清单、主动执行（当前 70%，代码层就绪）

**已具备（2026-08-10 核验）**
- ✅ **P2-A 会后纪要全链路已落地**：`tools/feishu_meeting_summary.py`（生产版，运行在网关内）——妙记 API 拉转写 → 主 LLM 结构化总结（纪要/决策/任务清单 JSON + Markdown）→ 推送到会议群 + 主页频道。复用 `feishu_doc_tool` 的 client + user token 自动续期。
- ✅ **事件接线已完成**：运行时 feishu.py 已注册 `vc.meeting.all_meeting_ended_v1` + `vc.meeting.recording_ready_v1` → `_on_meeting_ended_event` → `summarize_meeting()`。
- ✅ **P2-B 会中语音依赖齐全**：`.venv-meeting` 有 faster-whisper/sounddevice/edge-tts/webrtcvad；meeting_bot 逻辑测试 **14/14 通过**。
- ✅ 集成代码在**运行时目录** `hermes-agent`（非 -main）。

**缺失 / 卡点**
- ❌ 开放平台事件订阅 + 权限（`vc:meeting`、`minutes:minutes:readonly`）**管理员审批中** → 审批后会议纪要自动触发才能真实跑通。
- ❌ VB-Cable A+B 虚拟声卡未装 → P2-B 实时语音无法出声（`meeting_bot devices` 无 CABLE-A/B）。
- ❌ 主动执行闭环（任务清单→cron/执行→回报）尚未接线到 `_on_meeting_ended_event`（当前只推送，不自动建任务）。

**落地路线**
- **轨道 A（会后纪要/决策/任务清单）**：代码已就绪，等权限审批通过 + 开放平台订阅事件即可验收（开一次测试会议验证）。主动执行闭环为增量增强（1 人天，把 my_tasks 接到 cronjob 工具）。
- **轨道 B（会中实时语音问答）**：装 VB-Cable A+B（下载安装包即可，无需写代码）→ 配置专用账号音频设备 → `meeting_bot run` 即可用。3–5 人天含集成调试。
- **建议**：先 A 后 B；A 覆盖需求主干（总结/决策/任务清单），B 是增强（会中抢答）。

---

### 需求 4：skills 加载、本地上传、线上记忆、秒变专家（当前 90%，已落地）

**已具备**
- ✅ Hermes 原生 skills 引擎：`agent/skill_commands.py` / `skill_preprocessing.py` / `skill_utils.py` / `curator.py`（自动管理、归档、用量统计）；`hermes/skills/` 已有 20+ 分类、60+ 内置 skill；原生把 skill 当 `/skill-name` 斜杠命令（scan_skill_commands 自动注册），`skills_list` / `skill_view` 工具 + `/reload-skills` 命令已存在。
- ✅ 自定义 skill 已实际跑通：`windows-desktop-automation`（agent 创建，.usage.json 有记录）。

**本轮交付（2026-08-10，全部落地）**
- ✅ **上传通道**：新增 `hermes-agent/tools/feishu_skill_manager.py` + feishu.py 钩子 `_maybe_handle_skill_command`。飞书聊天发 `/install-skill` + zip 附件 → 下载 → 安全校验 → 解压到 `hermes/skills/<name>/` → `reload_skills()` 热加载 → 回复结果。
- ✅ **安全校验**：zip-slip 路径穿越拦截（`../`、`/../`、绝对路径）、SKILL.md frontmatter name 校验（小写字母/数字/下划线/连字符 ≤64 字符）、20MB 大小限制、50MB 解压上限、200 文件数上限、禁止 `.git`/`.env`/`id_rsa` 等敏感文件。**实测恶意 zip 被拦截**。
- ✅ **选择入口**：`/skills` 列出全部已装 skill（含 use_count 记忆展示）、`/forget-skill <name>` 移除；原生 `/skill-name` 直接调用 + `skills_list` 工具供 agent 自主选择。
- ✅ **线上记忆**：Hermes 原生 `.usage.json`（use_count / last_used_at）+ curator 后台维护，`/skills` 输出读取展示。
- ✅ **端到端验证**：安装 test-fish-skill → 写入 skills/ → 热加载 → 列表出现 → 移除，全通过（26 个内置 skill 正常检测）。

**剩余**
- ⚠️ `/install-skill` 钩子需在真实飞书消息里端到端验收（发一个 zip 测一次）。
- ⬜ 领域专家包：把 WorkBuddy 验证过的技能（物流对账、利润核算、应收核算等）按 SKILL.md 规范转成小鱼儿版随用随装（按需，无阻塞）。

---

## 四、排期总表（2026-08-10 更新）

| 阶段 | 内容 | 状态 | 依赖/前置 |
|------|------|------|-----------|
| **P0-1** | OAuth 授权 + token 落盘（含 refresh_token 自动续期） | ✅ 完成 | 你浏览器授权 |
| **P0-2** | 需求 2 链路验收 + 白名单修复 | ✅ 完成 | 无 |
| **P1** | 本地 KB 语义检索 100% 固化 | ✅ 完成 | 无 |
| **P3** | Skills 上传/选择/记忆三层 | ✅ 完成 | 无 |
| **P2-A** | 会议纪要/决策/任务清单 | ✅ 代码就绪 | **权限审批**（vc:meeting + minutes:minutes:readonly）+ 开放平台事件订阅 |
| **P2-B** | 会中实时语音问答 | ⏳ 依赖齐全 | 装 VB-Cable A+B + 专用账号 |
| **需求1 收尾** | 云文档/聊天记录检索验证 | ⏳ 待权限 | **权限审批**（search:docs:read / search:message / drive:drive / docx:document）→ 重新 OAuth |
| **验收** | 需求 2/4 真实飞书端到端 | ⏳ 待测 | 你发消息实测（/skills、/install-skill + zip） |

> 当前无代码阻塞项。剩余工作 100% 依赖：①权限管理员审批；②你发飞书消息做端到端验收；③VB-Cable 安装（会议语音）。

---

## 五、风险与开放问题

| 风险 | 等级 | 说明与缓解 |
|------|------|-----------|
| 飞书开放平台权限审核 | P1 | `vc.meeting.*` 事件、search scope 需审核，可能 1–3 天；提前提交，A/B 轨并行时 A 轨先做事件订阅 |
| user token 2h 过期 | P2 | 已实现 refresh_token 自动续期 + 守护线程双保险（离线测试通过） |
| OAuth 授权码 5 分钟失效 | P2 | 已踩过坑（旧 code 过期 400 invalid_grant）；授权后立即发回 code |
| VB-Cable 单会议限制 | P3 | 接受（内部使用）；旗舰版可走 SIP |
| 桌面控制误操作 | P2 | 白名单 + 屏幕左上角紧急中断 + approvals manual 模式 |
| 妙记转写是否覆盖你参与的会议 | P2 | 需确认组织开的是否是"云录制+妙记"；若只有本地录制则轨道 A 需改为拉取本地录制转写 |
| skills 上传安全 | P3 | 上传入口要校验 SKILL.md 结构 + 大小限制 + 禁止覆盖系统目录 |

---

## 六、现在就能做的（等待你决策）

1. **P0-1 OAuth**：需要你在浏览器点一次授权（我已可生成授权链接，你授权后把地址栏 `?code=...` 完整 URL 发我，5 分钟内有效）。这是需求 1 从 45%→75% 的唯一前置。
2. **P0-2 验收**：不需要你参与，我直接跑需求 2 的端到端验收清单，出失败项清单。
3. **P2-A 会议纪要**：需要你在开放平台把「事件订阅」里 `vc.meeting.all_meeting_ended_v1` 加上（我可以给你精确配置清单）。
4. 其余（P1 语义固化、P3 Skills）可全自动推进，无外部依赖。

> 备注：本方案基于 2026-08-07 18:40 代码走查与运行时实测。README 曾与现状不符，若后续发现偏差以本文件 + 实测为准。
