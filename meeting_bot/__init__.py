"""Real-time voice participation in Feishu meetings.

Feishu's open platform exposes meeting *metadata* and *control* (`vc.*`), plus
post-hoc transcripts (妙记) — but no server-side media stream. So audio has to
come from a client-side transport. This package keeps the pipeline
(VAD → ASR → LLM → TTS) transport-agnostic and swaps the audio source:

* ``loopback`` — a headless Feishu client next to a pair of virtual audio
  cables. Works today on any plan.
* ``sip`` — Room Connector SIP/H.323 dial-in. Cleaner, needs 企业版/旗舰版.

See ``README.md`` in this directory for setup.
"""

from .brain import Address, Addressing, Brain
from .config import BotConfig
from .pipeline import MeetingBot
from .vc_events import EVENT_NAMES, MeetingSessionManager, invite_to_meeting

__all__ = [
    "Address",
    "Addressing",
    "Brain",
    "BotConfig",
    "MeetingBot",
    "MeetingSessionManager",
    "EVENT_NAMES",
    "invite_to_meeting",
]
