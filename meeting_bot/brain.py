"""Decide when to speak, and what to say.

Two responsibilities, deliberately kept apart:

* :class:`Addressing` is pure text logic — given a transcript line, is the bot
  being talked to?  No network, no state beyond config, trivially testable.
* :class:`Brain` owns the rolling conversation and the LLM call.

The LLM is reached over the OpenAI-compatible ``/chat/completions`` route, so
any gateway works (JeasAPI, DeepSeek, a local vLLM). The key is read from
config, which reads it from the environment; it is never logged.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass

import httpx

from .config import BrainConfig

logger = logging.getLogger(__name__)

# Chinese and ASCII question marks, plus the interrogatives that routinely show
# up in meeting speech without any terminal punctuation from the ASR.
_QUESTION_MARKS = ("?", "？")
_QUESTION_WORDS = (
    "什么", "怎么", "怎样", "如何", "为什么", "为何", "哪个", "哪些", "哪里",
    "多少", "是不是", "有没有", "能不能", "可不可以", "行不行", "对吗", "吗",
    "what", "when", "where", "which", "who", "why", "how", "can you",
    "could you", "should we", "do we", "is it", "are we",
)

# Stripped from the front of an utterance once the wake word matched, so the
# model sees "帮我总结一下" rather than "小助手，帮我总结一下".
_LEADING_PUNCT = "，,。.、！!？?：: \t"


@dataclass(slots=True)
class Address:
    """Outcome of the addressing check."""

    addressed: bool
    reason: str
    query: str


class Addressing:
    """Wake-word and direct-question detection over transcript text."""

    def __init__(self, config: BrainConfig) -> None:
        self._config = config
        self._wake_patterns = [
            re.compile(re.escape(word), re.IGNORECASE)
            for word in config.wake_words
            if word.strip()
        ]

    def check(self, text: str) -> Address:
        cleaned = (text or "").strip()
        if not cleaned:
            return Address(False, "empty", "")

        for pattern in self._wake_patterns:
            match = pattern.search(cleaned)
            if match is None:
                continue
            query = (cleaned[: match.start()] + cleaned[match.end() :]).strip(
                _LEADING_PUNCT
            )
            return Address(True, f"wake:{pattern.pattern}", query or cleaned)

        if self._config.answer_all_questions and self._is_question(cleaned):
            return Address(True, "question", cleaned)

        return Address(False, "not-addressed", cleaned)

    @staticmethod
    def _is_question(text: str) -> bool:
        if any(mark in text for mark in _QUESTION_MARKS):
            return True
        lowered = text.lower()
        return any(word in lowered for word in _QUESTION_WORDS)


class Brain:
    """Rolling meeting context plus the LLM call that answers questions."""

    def __init__(self, config: BrainConfig) -> None:
        self._config = config
        self._addressing = Addressing(config)
        # maxlen counts messages; each turn is a user line plus a bot line.
        self._history: deque[dict[str, str]] = deque(maxlen=config.max_context_turns * 2)
        self._client: httpx.AsyncClient | None = None

    @property
    def addressing(self) -> Addressing:
        return self._addressing

    async def start(self) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._config.base_url.rstrip("/"),
                timeout=self._config.timeout,
            )

    async def stop(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def observe(self, text: str, speaker: str | None = None) -> None:
        """Record a heard line without answering it.

        Everything said in the meeting goes through here, so that when the bot
        *is* addressed it already has the discussion as context.
        """

        cleaned = (text or "").strip()
        if not cleaned:
            return
        content = f"{speaker}: {cleaned}" if speaker else cleaned
        self._history.append({"role": "user", "content": content})

    def clear(self) -> None:
        self._history.clear()

    async def respond(self, text: str, speaker: str | None = None) -> str:
        """Answer ``text``. Returns "" when the reply should be skipped."""

        reply = await self._complete(text, speaker)
        reply = self._trim(reply)
        if reply:
            self._history.append({"role": "assistant", "content": reply})
        return reply

    async def _complete(self, text: str, speaker: str | None) -> str:
        if self._client is None:
            await self.start()
        assert self._client is not None

        if not self._config.api_key:
            logger.error("no LLM api key configured; set MEETING_BOT_LLM_API_KEY")
            return ""

        question = f"{speaker}: {text}" if speaker else text
        messages = [{"role": "system", "content": self._config.system_prompt}]
        messages.extend(self._history)
        messages.append({"role": "user", "content": question})

        payload = {
            "model": self._config.model,
            "messages": messages,
            "temperature": 0.4,
            # Voice replies are short; cap generation so a runaway answer cannot
            # hold the meeting floor.
            "max_tokens": 400,
        }

        try:
            response = await self._client.post(
                "/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self._config.api_key}"},
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            logger.error(
                "LLM call failed: %s %s", exc.response.status_code, exc.response.text[:200]
            )
            return ""
        except Exception:
            logger.exception("LLM call failed")
            return ""

        try:
            return (data["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError):
            logger.error("unexpected LLM response shape: %r", data)
            return ""

    def _trim(self, reply: str) -> str:
        """Keep spoken replies short — TTS latency scales with length."""

        limit = self._config.reply_char_limit
        if limit <= 0 or len(reply) <= limit:
            return reply
        head = reply[:limit]
        # Prefer cutting at a sentence boundary so the speech does not stop
        # mid-clause.
        for mark in ("。", "！", "？", ".", "!", "?", "；", ";", "，", ","):
            idx = head.rfind(mark)
            if idx >= limit // 2:
                return head[: idx + 1]
        return head
