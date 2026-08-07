# meeting_bot — 飞书会议语音助手

让 Hermes 以语音参与飞书会议：听取讨论内容，在被呼叫时实时回答问题。

## 工作原理

飞书开放平台提供 `vc.*` API（会议元数据和控制）和妙记（录制后转写），但**没有服务端音频流接口**。音频必须从客户端获取，因此本包将管线（VAD → ASR → LLM → TTS）与传输层解耦：

* **loopback** — 无头飞书客户端 + 虚拟声卡（VB-Cable）。任何版本立即可用。
* **sip** — Room Connector SIP/H.323 拨入。更干净，需要企业版/旗舰版。
* **sdk** — 官方 VC SDK（C++，按需提供）。适用于商业产品。

当前实现：**loopback**，适合内部使用和原型验证。

---

## 快速开始

### 1. 安装虚拟声卡

下载 [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) **A + B**（两个独立安装包）：

* CABLE-A: 会议音频 → bot 输入
* CABLE-B: bot 输出 → 会议麦克风

安装完成后重启。运行 `python -m meeting_bot devices` 确认看到：

```
CABLE-A Output (in, 48000 Hz)
CABLE-B Input  (out, 48000 Hz)
```

### 2. 配置飞书机器人账号

创建一个**专用账号**作为会议助手（不要复用个人账号）：

1. 注册新飞书账号（手机/邮箱）
2. 加入你的组织
3. 在飞书桌面端登录该账号
4. **系统设置 → 音视频**：
   * 扬声器：`CABLE-A Input`
   * 麦克风：`CABLE-B Output`
   * 关闭回声消除（bot 已经处理了环路）

保持飞书客户端运行，最小化即可。

### 3. 配置权限和事件订阅

进入 [飞书开放平台](https://open.feishu.cn/app) 找到你的应用：

**权限范围** (Scopes)：
* `vc:meeting` — 读取会议信息、邀请参会者
* `vc:meeting:readonly` — 会议元数据（可选，用于日志）
* `minutes:minutes:readonly` — 妙记转写（暂未使用）

**事件订阅** (Event Subscriptions)：
* `vc.meeting.all_meeting_started_v1` — 会议开始
* `vc.meeting.all_meeting_ended_v1` — 会议结束
* `vc.meeting.join_meeting_v1` — 成员加入（可选）
* `vc.meeting.leave_meeting_v1` — 成员离开（可选）

订阅后需审核通过才能收到事件。

### 4. 安装依赖

项目根目录已有专用虚拟环境 `.venv-meeting`（不污染系统 Python）：

```bash
.venv-meeting/Scripts/python.exe -m pip install \
  "httpx[socks]==0.28.1" "PyYAML==6.0.2" "numpy==2.4.3" "sounddevice==0.5.5" \
  "webrtcvad-wheels==2.0.14" "edge-tts==7.2.7" "faster-whisper==1.2.1"
```

或通过 extra 安装（在 `hermes/hermes-agent-main/` 下）：

```bash
pip install -e ".[meeting-bot]"
```

`webrtcvad-wheels` 是提供预编译 wheel 的维护分支（原版 `webrtcvad` 需要 C 编译器）。缺失时会自动降级为 RMS 能量门限，噪音环境下准确度明显下降，但可运行。

首次运行会从 HuggingFace 下载 Whisper 模型（`small` 约 500 MB，缓存在 `~/.cache/huggingface`），耗时约 2–3 分钟。

### 5. 环境变量

创建 `hermes/.env`（如果还没有）：

```bash
# LLM 配置（从 hermes/config.yaml custom_providers 自动继承，或显式设置）
MEETING_BOT_LLM_BASE_URL=https://api.tokenfree.shop/v1
MEETING_BOT_LLM_API_KEY=sk-...
MEETING_BOT_LLM_MODEL=gpt-5.4

# 唤醒词（多个用逗号分隔）
MEETING_BOT_WAKE_WORDS=小助手,助手,hermes

# 音频设备（默认值如下，通常无需改动）
MEETING_BOT_INPUT_DEVICE=CABLE-A Output
MEETING_BOT_OUTPUT_DEVICE=CABLE-B Input

# 转写模型：tiny, base, small, medium（越大越准，越慢）
MEETING_BOT_ASR_MODEL=small
# 引导 Whisper 输出简体而非繁体。留空则关闭。
MEETING_BOT_ASR_PROMPT=以下是简体中文会议记录。

# 是否回答所有问题（不仅限唤醒词）
MEETING_BOT_ANSWER_ALL=false
```

可选配置见 [config.py](config.py) 的字段注释。

### 6. 验证

不需要会议或虚拟声卡，即可验证除传输层以外的全部环节：

```bash
# 纯逻辑测试（重采样、VAD、唤醒词、事件解析），无需模型
.venv-meeting/Scripts/python.exe -m meeting_bot.tests.test_logic

# 端到端：TTS 合成 → MP3 解码 → 重采样 → VAD → Whisper → 唤醒词判定
.venv-meeting/Scripts/python.exe -m meeting_bot.tests.roundtrip
```

本机实测结果：14/14 逻辑测试通过；roundtrip 中 ASR 实时率 (RTF) 0.54–0.75，即 4.8 秒音频约需 2.6 秒转写。

### 7. 启动

```bash
# 测试 TTS 输出路径（飞书客户端应该听到机器人说话）
python -m meeting_bot say "大家好，我是会议助手"

# 进入会议并保持监听
python -m meeting_bot run
```

启动后，在飞书会议中**将机器人账号拉入会议**（右键 → 邀请），bot 会自动应答并开始监听。

---

## 使用

### 在会议中呼叫

说出唤醒词 + 你的问题：

* "**小助手**，帮我总结一下刚才讨论的要点"
* "**助手**，下周的 deadline 是哪天？"
* "**Hermes**, what's the ETA for the API integration?"

Bot 会：
1. 实时转写所有发言，作为上下文
2. 检测到唤醒词时，将问题发送给 LLM
3. 语音播报回答（自动限制在 220 字以内，保持简洁）

### 合规提醒

* **透明度**：Bot 在入会时会自动发送文字消息："会议助手已加入本次会议，会实时听取讨论并在被呼叫时回答问题。如需停止，请将我移出会议。"
* **专用账号**：使用独立的"会议助手"账号，头像和昵称清晰标识其身份。
* **仅限内部**：Loopback 方案适合团队内部使用，不适合作为 SaaS 提供给其他租户（隐私和可扩展性问题）。

---

## 架构

```
Feishu meeting (speaker) → CABLE-A → sounddevice capture
                                     ↓
                               VAD segmentation
                                     ↓
                               faster-whisper ASR (16kHz)
                                     ↓
                          wake-word / question detection
                                     ↓
                            LLM (OpenAI-compatible)
                                     ↓
                               edge-tts synthesis
                                     ↓
sounddevice playback → CABLE-B → Feishu meeting (mic)
```

### 模块

* **config.py** — 环境变量驱动的配置，从 `hermes/config.yaml` 继承 LLM 凭证
* **audio.py** — VAD 分段（webrtcvad + 能量检测）、采样率转换
* **transport.py** — 音频传输层接口（loopback / sip）
* **speech.py** — ASR（faster-whisper）和 TTS（edge-tts）
* **brain.py** — 唤醒词检测 + LLM 对话管理
* **pipeline.py** — 主循环：reader 消费音频帧，worker 转写并应答
* **vc_events.py** — 飞书会议生命周期事件处理
* **__main__.py** — CLI：`devices` / `run` / `say`

### 集成到 Hermes

在 `hermes/hermes-agent-main/gateway/platforms/feishu.py` 的 `_build_event_handler` 中注册：

```python
from meeting_bot import MeetingSessionManager, EVENT_NAMES
from meeting_bot.config import BotConfig

# 在 FeishuAdapter.__init__ 里初始化：
self._meeting_mgr = MeetingSessionManager(
    BotConfig.from_env(),
    announce=self._announce_in_meeting,
)

# 在 _build_event_handler 里注册：
for event_name in EVENT_NAMES:
    handler.register_p2_customized_event(
        event_name,
        lambda data, evt=event_name: self._on_vc_event(evt, data),
    )

# 添加回调：
async def _on_vc_event(self, event_name: str, data: Any) -> None:
    if "started" in event_name:
        await self._meeting_mgr.on_meeting_started(data)
    elif "ended" in event_name:
        await self._meeting_mgr.on_meeting_ended(data)
```

详见下一节。

---

## 已知限制

* **单会议**：Loopback 绑定一对虚拟声卡，同时只能服务一个会议。
* **Windows 专属**：VB-Cable 是 Windows 软件；macOS 用 BlackHole，Linux 用 PulseAudio loopback。
* **无 GUI**：飞书客户端必须保持登录，但可以最小化。
* **延迟**：ASR (0.5–2s) + LLM (3–5s) + TTS (1s)，总计 5–8s。Wake word 触发后立即开始处理。
* **中英混合**：Faster-whisper 支持，但 edge-tts 的中文音色遇到英文单词时发音生硬。

---

## 下一步

* **SIP transport** — Room Connector 拨入，无需虚拟声卡
* **实时转写展示** — 将 ASR 结果推送到会议文档或飞书机器人消息卡片
* **多会议支持** — 为每个会议启动独立的音频管线（需要多组虚拟声卡或 SIP）
* **Speaker diarization** — 识别谁在说话，而不是统一记为"会议"

---

## 故障排查

### Bot 听不到会议音频

1. `python -m meeting_bot devices` — 确认 `CABLE-A Output` 存在
2. 飞书客户端 **音视频设置** — 扬声器是否选中 `CABLE-A Input`
3. Windows 声音设置 — `CABLE-A Input` 不是系统默认设备（否则所有声音都会被 bot 听到）

### Bot 说话了但会议里听不到

1. 飞书客户端麦克风是否选中 `CABLE-B Output`
2. 会议中麦克风是否静音（右下角图标）
3. `python -m meeting_bot say "测试"` — 应该在会议里听到

### LLM 404 / model_not_found

`hermes/config.yaml` 的 `custom_providers` 条目可能过时。检查：

```bash
python -c "from meeting_bot.config import BotConfig; print(BotConfig.from_env().brain.model)"
```

如果显示 `gemini-3-flash`，设置环境变量覆盖：

```bash
export MEETING_BOT_LLM_MODEL=gpt-5.4
```

### 转写不准确

* 升级模型：`MEETING_BOT_ASR_MODEL=medium`（slower, 更准）
* 检查麦克风音量：太小会影响 VAD
* 关闭飞书的噪音抑制：bot 需要原始音频

### 转写出现繁体字，唤醒词失效

Whisper 会逐段自行决定简繁，简体输入也可能返回「我們下週要發布」。这会导致唤醒词匹配不到。默认已通过 `MEETING_BOT_ASR_PROMPT` 引导简体输出；若仍出现，尝试加强提示：

```bash
MEETING_BOT_ASR_PROMPT=以下是简体中文会议记录，请使用简体字。
```

用 roundtrip 验证唤醒词能否通过 ASR：

```bash
.venv-meeting/Scripts/python.exe -m meeting_bot.tests.roundtrip
```

### 机器人自己把自己的话转写了

`LoopbackTransport` 在播放期间会丢弃采集帧并清空队列（见 [transport.py:172-191](transport.py#L172-L191)）。如果仍有回环，检查飞书客户端的**回声消除**是否已关闭，以及 `CABLE-A Input` 是否被误设为系统默认播放设备。

---

## License

MIT — 仅供学习和内部使用。飞书 API 使用需遵守飞书开放平台服务协议。
