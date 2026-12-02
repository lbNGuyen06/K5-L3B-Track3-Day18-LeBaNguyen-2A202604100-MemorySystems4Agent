from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import estimate_tokens, extract_profile_updates, is_question_text, merge_facts
from model_provider import build_chat_model

# Các trường có thể được hỏi trong thread, cùng cụm từ nhận biết câu hỏi về trường đó.
_QUESTION_FIELDS = {
    "name": ("tên",),
    "location": ("ở đâu", "còn ở", "đang ở", "sống", "nơi"),
    "profession": ("nghề", "làm gì", "làm nghề"),
    "response_style": ("style", "trả lời"),
    "favorite_drink": ("đồ uống", "uống"),
    "favorite_food": ("món ăn",),
    "pet": ("nuôi", "thú cưng", "con gì"),
    "interests": ("quan tâm",),
}
_FIELD_LABELS = {
    "name": "tên là",
    "location": "đang ở",
    "profession": "làm nghề",
    "response_style": "style trả lời là",
    "favorite_drink": "đồ uống là",
    "favorite_food": "món ăn là",
    "pet": "nuôi",
    "interests": "quan tâm đến",
}


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """TODO CP2: implement Agent A.

    Requirements:
    - Within-session memory only
    - No persistent `User.md`
    - Should forget long-term facts across new threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP2: return the agent response and token accounting.

        Pseudocode:
        - If a live agent exists, call the live path.
        - Otherwise use a deterministic offline path.

        Return contract (dùng chung cho benchmark và chấm tự động):
        - trả về `dict` có ít nhất key `"response"` (str): câu trả lời của agent
        - có thể thêm key khác, ví dụ `"prompt_tokens"`, `"mode"`
        """

        # Baseline không có live path, nên luôn dùng offline. user_id không được dùng để tra cứu gì:
        # chỉ thread_id quyết định lịch sử, nên fact không đi sang thread khác.
        return self._reply_offline(thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.token_usage if session else 0

    def prompt_token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.prompt_tokens_processed if session else 0

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP2: implement a simple offline behavior.

        Suggested behavior:
        - Store the new user message in the session
        - Generate a short deterministic reply
        - Update token counts
        - Never remember facts across different thread ids
        """

        session = self.sessions.setdefault(thread_id, SessionState())
        # Prompt của lượt này = toàn bộ lịch sử thread + message hiện tại (đếm một lần).
        prompt_tokens = estimate_tokens(message) + sum(estimate_tokens(m["content"]) for m in session.messages)
        session.messages.append({"role": "user", "content": message})
        response = self._answer(session.messages, message)
        session.messages.append({"role": "assistant", "content": response})
        session.prompt_tokens_processed += prompt_tokens
        session.token_usage += estimate_tokens(message) + estimate_tokens(response)
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _answer(self, history: list[dict[str, str]], message: str) -> str:
        """Trả lời deterministic dựa trên fact đã nói trong chính thread này."""

        if not is_question_text(message):
            return "Mình đã ghi nhận."
        facts: dict[str, str] = {}
        for item in history:
            if item["role"] == "user":
                facts = merge_facts(facts, extract_profile_updates(item["content"]))
        lowered = message.casefold()
        asked = [field for field, cues in _QUESTION_FIELDS.items() if any(cue in lowered for cue in cues)]
        if not asked:
            return "Mình chưa hiểu câu hỏi này."
        known = [f"{_FIELD_LABELS[field]} {facts[field]}" for field in asked if field in facts]
        if not known:
            return "Trong cuộc trò chuyện này mình chưa có thông tin đó."
        return "Theo cuộc trò chuyện này: " + "; ".join(known) + "."

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Optionally wire `create_agent` + `InMemorySaver` here.

        Use `build_chat_model(self.config.model)` so the baseline can run with any supported provider.
        """

        raise NotImplementedError
