"""Feishu VC glue: start the audio loop when a meeting begins, stop when it ends.

Feishu gives us metadata and control over `vc.*` — who is in the meeting, when
it started, and an invite endpoint — but **no server-side audio**. So the events
here are the trigger and the bookkeeping; the audio itself comes from whatever
transport `pipeline` is configured with.

The lifecycle handlers are wired from the platform adapter via
`register_p2_customized_event("vc.meeting.all_meeting_started_v1", ...)`.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Optional

from .config import BotConfig
from .pipeline import MeetingBot

logger = logging.getLogger(__name__)

MEETING_STARTED = "vc.meeting.all_meeting_started_v1"
MEETING_ENDED = "vc.meeting.all_meeting_ended_v1"
MEETING_JOINED = "vc.meeting.join_meeting_v1"
MEETING_LEFT = "vc.meeting.leave_meeting_v1"

EVENT_NAMES = (MEETING_STARTED, MEETING_ENDED, MEETING_JOINED, MEETING_LEFT)


def _dig(payload: Any, *path: str) -> Any:
    """Walk dicts and objects alike — lark-oapi hands back both shapes."""
    current = payload
    for key in path:
        if current is None:
            return None
        if isinstance(current, dict):
            current = current.get(key)
        else:
            current = getattr(current, key, None)
    return current


def extract_meeting_id(payload: Any) -> Optional[str]:
    for path in (
        ("event", "meeting", "id"),
        ("event", "meeting", "meeting_id"),
        ("meeting", "id"),
    ):
        value = _dig(payload, *path)
        if value:
            return str(value)
    return None


def extract_topic(payload: Any) -> str:
    for path in (("event", "meeting", "topic"), ("meeting", "topic")):
        value = _dig(payload, *path)
        if value:
            return str(value)
    return "(untitled)"


class MeetingSessionManager:
    """One audio pipeline at a time, keyed by meeting id.

    The loopback transport binds a single pair of virtual cables, so it cannot
    serve two meetings at once. Attempting to would silently mix both meetings'
    audio; we refuse instead.
    """

    def __init__(
        self,
        config: BotConfig,
        *,
        announce: Optional[Callable[[str, str], Awaitable[None]]] = None,
    ) -> None:
        self._config = config
        self._announce = announce
        self._bot: MeetingBot | None = None
        self._meeting_id: str | None = None
        self._lock = asyncio.Lock()

    @property
    def active_meeting_id(self) -> str | None:
        return self._meeting_id

    async def on_meeting_started(self, payload: Any) -> None:
        meeting_id = extract_meeting_id(payload)
        if not meeting_id:
            logger.warning("[meeting-bot] meeting-started event without an id")
            return
        await self.join(meeting_id, topic=extract_topic(payload))

    async def on_meeting_ended(self, payload: Any) -> None:
        meeting_id = extract_meeting_id(payload)
        if meeting_id and meeting_id != self._meeting_id:
            return
        await self.leave()

    async def join(self, meeting_id: str, topic: str = "") -> bool:
        async with self._lock:
            if self._bot is not None:
                if self._meeting_id == meeting_id:
                    return True
                logger.warning(
                    "[meeting-bot] already in meeting %s; ignoring %s",
                    self._meeting_id,
                    meeting_id,
                )
                return False
            bot = MeetingBot(self._config)
            try:
                await bot.start()
            except Exception:
                logger.exception("[meeting-bot] failed to start audio pipeline")
                try:
                    await bot.stop()
                except Exception:
                    logger.debug("[meeting-bot] cleanup failed", exc_info=True)
                return False
            self._bot = bot
            self._meeting_id = meeting_id
            logger.info("[meeting-bot] joined meeting %s (%s)", meeting_id, topic)

        if self._announce is not None:
            try:
                await self._announce(
                    meeting_id,
                    "会议助手已加入本次会议，会实时听取讨论并在被呼叫时回答问题。"
                    "如需停止，请将我移出会议。",
                )
            except Exception:
                logger.debug("[meeting-bot] announce failed", exc_info=True)
        return True

    async def leave(self) -> None:
        async with self._lock:
            bot, meeting_id = self._bot, self._meeting_id
            self._bot = None
            self._meeting_id = None
        if bot is None:
            return
        try:
            await bot.stop()
        except Exception:
            logger.exception("[meeting-bot] error while stopping pipeline")
        logger.info("[meeting-bot] left meeting %s", meeting_id)


async def invite_to_meeting(
    user_access_token: str,
    meeting_id: str,
    invitee_ids: list[str],
    *,
    user_id_type: str = "open_id",
    domain: str = "https://open.feishu.cn",
) -> bool:
    """Ask Feishu to ring a participant into an ongoing meeting.

    This is how the bot's dedicated assistant account gets pulled in: the
    account is signed into a headless Feishu client next to the virtual cables,
    and this call makes that client's phone ring.

    Two constraints from the API, both easy to trip over:

    * it takes a **user_access_token**, not a tenant token, and that user must
      already be in the meeting (error 122003 otherwise);
    * at most 10 invitees per call.
    """

    import httpx

    ids = [i for i in invitee_ids if i][:10]
    if not ids:
        return False

    url = f"{domain.rstrip('/')}/open-apis/vc/v1/meetings/{meeting_id}/invite"
    payload = {"invitees": [{"id": i, "user_type": 1} for i in ids]}

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.patch(
                url,
                json=payload,
                params={"user_id_type": user_id_type},
                headers={
                    "Authorization": f"Bearer {user_access_token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
            )
            response.raise_for_status()
            data = response.json()
    except Exception:
        logger.exception("[meeting-bot] invite call failed")
        return False

    if data.get("code"):
        logger.error(
            "[meeting-bot] invite rejected: code=%s msg=%s",
            data.get("code"),
            data.get("msg"),
        )
        return False

    results = (data.get("data") or {}).get("invite_results") or []
    failed = [r.get("id") for r in results if r.get("status") != 1]
    if failed:
        logger.warning("[meeting-bot] invite failed for: %s", ", ".join(map(str, failed)))
    return not failed
