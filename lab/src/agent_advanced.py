from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import (
    PROFILE_FIELDS,
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
    is_question_text,
    merge_facts,
)
from model_provider import build_chat_model


# Các field có thể được hỏi, cùng cụm từ nhận biết câu hỏi và nhãn dùng trong câu trả lời.
_QUESTION_CUES = {
    "name": ("tên",),
    "location": ("ở đâu", "còn ở", "đang ở", "sống", "nơi"),
    "profession": ("nghề", "làm gì", "làm nghề"),
    "response_style": ("style", "trả lời"),
    "favorite_drink": ("đồ uống", "uống"),
    "favorite_food": ("món ăn",),
    "pet": ("nuôi", "thú cưng", "con gì"),
    "interests": ("quan tâm",),
}
_ANSWER_LABELS = {
    "name": "tên là",
    "location": "đang ở",
    "profession": "làm nghề",
    "response_style": "style trả lời là",
    "favorite_drink": "đồ uống là",
    "favorite_food": "món ăn là",
    "pet": "nuôi",
    "interests": "quan tâm đến",
}


def _read_profile_facts(text: str) -> dict[str, str]:
    """Đọc các dòng `- Nhãn: giá trị` của User.md thành dict theo key của PROFILE_FIELDS."""

    key_by_label = {label: key for key, label in PROFILE_FIELDS.items()}
    facts: dict[str, str] = {}
    for line in text.splitlines():
        if not line.startswith("- ") or ": " not in line:
            continue
        label, value = line[2:].split(": ", 1)
        key = key_by_label.get(label)
        if key:
            facts[key] = value.strip()
    return facts


def _upsert_profile_lines(text: str, facts: dict[str, str]) -> str:
    """Cập nhật đúng dòng của từng field trong User.md; field chưa có thì thêm vào cuối."""

    lines = text.splitlines() or ["# User.md"]
    for key, value in facts.items():
        label = PROFILE_FIELDS.get(key)
        if not label:
            continue
        line = f"- {label}: {value}"
        prefix = f"- {label}:"
        for index, existing in enumerate(lines):
            if existing.startswith(prefix):
                lines[index] = line
                break
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """TODO CP3: implement Agent B / Advanced Agent.

    Required memory layers:
    1. within-session memory
    2. persistent `User.md`
    3. compact memory for long threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP3: route between offline mode and live mode.

        Return contract (dùng chung cho benchmark và chấm tự động):
        - trả về `dict` có ít nhất key `"response"` (str): câu trả lời của agent
        - có thể thêm key khác, ví dụ `"prompt_tokens"`, `"mode"`
        """

        # Phần bắt buộc chỉ có đường offline; live path là bonus.
        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return self.compact_memory.compaction_count(thread_id)

    def _remember_turn(self, thread_id: str, role: str, content: str) -> None:
        """Bước 2 của CP3: đưa một message vào compact memory của đúng thread."""

        self.compact_memory.append(thread_id, role, content)

    def _update_profile(self, user_id: str, message: str) -> dict[str, str]:
        """Bước 1 của CP3: trích fact từ message rồi ghi vào User.md của đúng user."""

        facts = extract_profile_updates(message)
        if facts:
            current = self.profile_store.read_text(user_id)
            merged = merge_facts(_read_profile_facts(current), facts)
            updates = {key: merged[key] for key in facts}
            self.profile_store.write_text(user_id, _upsert_profile_lines(current, updates))
        return facts

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """TODO CP3: implement the deterministic advanced path.

        Pseudocode:
        1. Extract stable profile facts from the incoming message.
        2. Persist those facts into `User.md`.
        3. Append the message into compact memory.
        4. Estimate prompt-context load from `User.md` + summary + recent messages.
        5. Generate a response that can answer long-term recall questions.
        6. Append the assistant reply and update token counters.
        """

        self._update_profile(user_id, message)  # 1. trích fact, ghi User.md
        self._remember_turn(thread_id, "user", message)  # 2. đưa message user vào compact memory
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)  # 3. đo prompt
        response = self._offline_response(user_id, thread_id, message)  # 4. sinh câu trả lời
        self._remember_turn(thread_id, "assistant", response)  # 5. đưa câu trả lời vào compact memory
        self.thread_prompt_tokens[thread_id] = self.thread_prompt_tokens.get(thread_id, 0) + prompt_tokens
        self.thread_tokens[thread_id] = (
            self.thread_tokens.get(thread_id, 0) + estimate_tokens(message) + estimate_tokens(response)
        )
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        """TODO CP3: estimate the context carried into one turn.

        Hint:
        - Include `User.md`
        - Include compact summary text
        - Include recent kept messages
        """

        # Message hiện tại đã nằm trong recent (bước append đi trước), nên chỉ đếm qua context một lần.
        total = estimate_tokens(self.profile_store.read_text(user_id))
        context = self.compact_memory.context(thread_id)
        total += estimate_tokens(str(context["summary"]))
        for message in context["messages"]:
            total += estimate_tokens(str(message["content"]))
        return total

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        """TODO CP3: return a deterministic answer using persisted memory.

        Make sure the advanced agent can answer questions like:
        - "Mình tên gì?"
        - "Hiện tại mình làm nghề gì?"
        - "Nhắc lại style trả lời mình thích"
        - questions in the long stress dataset
        """

        if not is_question_text(message):
            return "Mình đã ghi nhận."
        facts = _read_profile_facts(self.profile_store.read_text(user_id))
        lowered = message.casefold()
        asked = [field for field, cues in _QUESTION_CUES.items() if any(cue in lowered for cue in cues)]
        if not asked:
            return "Mình chưa hiểu câu hỏi này."
        known = [f"{_ANSWER_LABELS[field]} {facts[field]}" for field in asked if field in facts]
        if not known:
            return "Trong hồ sơ của mình chưa có thông tin đó."
        return "Theo hồ sơ: " + "; ".join(known) + "."

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        raise NotImplementedError
