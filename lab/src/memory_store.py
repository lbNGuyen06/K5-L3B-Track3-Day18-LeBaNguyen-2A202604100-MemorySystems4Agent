from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from vi_text import find_known_locations, normalize_text, split_sentences

# user_id an toàn: chữ/số/gạch dưới/gạch ngang, không có "/", "\", ":" hay "..".
_SAFE_USER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


def estimate_tokens(text: str) -> int:
    """TODO CP1: implement a simple token estimator.

    Example idea:
    - Strip whitespace
    - Return 0 for empty text
    - Approximate tokens from character count, e.g. len(text) / 4
    """

    stripped = text.strip()
    if not stripped:
        return 0
    # Ước lượng thô: khoảng 4 ký tự cho một token; luôn trả về ít nhất 1 khi có nội dung.
    return max(1, len(stripped) // 4)


@dataclass
class UserProfileStore:
    """Persistent storage for `User.md`.

    TODO CP1:
    - Map each user id to one markdown file
    - Support read / write / edit operations
    - Optionally expose helpers like `facts()` or `upsert_fact()`
    """

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if not isinstance(user_id, str) or not _SAFE_USER_ID.fullmatch(user_id):
            raise ValueError(f"user_id không hợp lệ: {user_id!r}")
        return self.root_dir / user_id / "User.md"

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        if not search_text:
            return False
        content = self.read_text(user_id)
        if search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        return path.stat().st_size if path.exists() else 0


# Mệnh đề có các cụm này là phủ định hoặc đính chính: fact cũ bị bỏ, không lấy giá trị mới từ đó.
_NEGATION = ("không còn", "không sống", "không ở", "không làm", "không phải", "không thích")
# Mệnh đề có các cụm này là nhiễu (nơi đi họp, câu đùa), không được coi là fact thật.
_NOISE = ("chỉ là", "câu đùa", "đùa", "đi họp", "nơi đi")
_CLAUSE_SPLIT = re.compile(r"[,;]|\s+(?:và|nhưng)\s+", re.IGNORECASE)
_LOCATION_VERB = re.compile(r"\b(?:sống|ở|chuyển)\b", re.IGNORECASE)
_NAME = re.compile(r"^(?:(?:mình|tôi)\s+)?tên\s+(?:(?:mình|tôi)\s+)?(?:là\s+)?(.+)", re.IGNORECASE)
_PROFESSION = re.compile(
    r"\b(?:làm|nghề)\s+(?:nghề\s+|của\s+mình\s+|của\s+tôi\s+)?(?:vẫn\s+)?(?:là\s+)?(?!việc\b)(.+)",
    re.IGNORECASE,
)


def _clean(value: str) -> str:
    return value.strip(" .!?,;:")


# Câu yêu cầu nhắc lại thông tin, dù không có dấu hỏi: không được trích thành fact mới.
_REQUEST_CUES = ("nhắc lại", "nhắc giúp", "tóm tắt", "là gì", "là ai", "ở đâu", "đâu mới", "nhớ không", "thế nào")


def is_question_text(text: str) -> bool:
    """True nếu câu là câu hỏi hoặc yêu cầu nhắc lại (có dấu hỏi hoặc có cụm yêu cầu)."""

    lowered = text.casefold()
    return "?" in text or any(cue in lowered for cue in _REQUEST_CUES)


_STYLE_CUE = re.compile(r"\b(?:trả lời|style)\b", re.IGNORECASE)
_PREFERENCE_CUE = ("muốn", "thích", "ưu tiên", "hãy", "nên", "nhớ")
_DRINK = re.compile(r"\b(?:đồ uống|uống)\s+(?:yêu thích\s+|ưa thích\s+)?(?:là\s+)?(.+?)(?:\s+như cũ.*)?$", re.IGNORECASE)
_FOOD = re.compile(r"\b(?:món ăn|ăn)\s+(?:yêu thích\s+|ưa thích\s+)?(?:là\s+)?(.+)", re.IGNORECASE)
_PET = re.compile(r"\bnuôi\s+(?:(?:một|con|bé)\s+)*(.+)", re.IGNORECASE)
_INTEREST = re.compile(r"\bquan tâm\b.*?\b(?:là|đến)\s+(.+)", re.IGNORECASE)
_LIKE = re.compile(r"\bthích\s+(.+)", re.IGNORECASE)
# "thích" đi với cách diễn đạt, không phải chủ đề kỹ thuật: bỏ qua.
_LIKE_EXCLUDE = ("cách", "kiểu", "trả lời", "giải thích", "style", "bullet")


def _add_preferences(clause: str, facts: dict[str, str]) -> None:
    """Lấy sở thích ổn định (style, đồ uống, món ăn, thú cưng, mối quan tâm) từ một mệnh đề khẳng định."""

    lowered = clause.casefold()
    if _STYLE_CUE.search(clause) and any(cue in lowered for cue in _PREFERENCE_CUE):
        facts["response_style"] = _clean(clause)
        return
    for key, pattern in (("favorite_drink", _DRINK), ("favorite_food", _FOOD), ("pet", _PET)):
        match = pattern.search(clause)
        if match:
            facts[key] = _clean(match.group(1))
            return
    interest = None
    match = _INTEREST.search(clause)
    if match:
        interest = match.group(1)
    else:
        like = _LIKE.search(clause)
        if like and not any(word in lowered for word in _LIKE_EXCLUDE):
            interest = like.group(1)
    if interest:
        value = _clean(interest)
        previous = facts.get("interests")
        # Nhiều mối quan tâm trong cùng message được gộp lại, không ghi đè nhau.
        facts["interests"] = f"{previous}, {value}" if previous and value not in previous else (previous or value)


def extract_profile_updates(message: str) -> dict[str, str]:
    """TODO CP1: convert raw user text into stable profile facts.

    Field cần nhớ: xem `PROFILE_FIELDS` ở đầu file.

    Không cần viết regex cho mọi cách nói. Hai hướng đều hợp lệ:
    - đơn giản: giữ các câu khẳng định ổn định (bỏ câu hỏi) làm "ghi chú", recall bằng từ khoá
    - có cấu trúc (bonus): tách thành field theo `PROFILE_FIELDS`

    Có thể dùng helper cho sẵn trong `vi_text.py`: `normalize_text()`, `split_sentences()`,
    `find_known_locations()`.

    Pseudocode:
    1. Tách câu, bỏ câu hỏi.
    2. Lấy fact từ câu khẳng định; cẩn thận với đính chính ("không còn...", "giờ chuyển sang...")
       và nhiễu ("chỉ là câu đùa", "chỉ là nơi đi họp").
    3. Return only the facts that are confidently present in the message.
    """

    facts: dict[str, str] = {}
    for sentence in split_sentences(normalize_text(message)):
        if is_question_text(sentence):
            continue
        for clause in _CLAUSE_SPLIT.split(sentence):
            clause = clause.strip()
            lowered = clause.casefold()
            if not clause or any(word in lowered for word in _NOISE):
                continue
            if any(word in lowered for word in _NEGATION):
                continue
            name = _NAME.search(clause)
            if name:
                facts["name"] = _clean(name.group(1))
            profession = _PROFESSION.search(clause)
            if profession:
                facts["profession"] = _clean(profession.group(1))
            locations = find_known_locations(clause)
            if locations and _LOCATION_VERB.search(clause):
                # Trong cùng một message, mệnh đề sau đính chính mệnh đề trước.
                facts["location"] = locations[-1][0]
            _add_preferences(clause, facts)
    return facts


# Dòng có các cụm này thường chứa thông tin về người dùng, nên được ưu tiên khi phải cắt bớt.
_FACT_MARKERS = ("mình", "tôi", "tên", "sống", "làm", "thích", " ở ")
_SUMMARY_LINE_CHARS = 120


def _is_fact_like(line: str) -> bool:
    lowered = f" {line.casefold()} "
    return any(marker in lowered for marker in _FACT_MARKERS)


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """TODO CP1: create a compact summary of older messages.

    This can be heuristic text concatenation first.
    Later, you can replace it with an LLM-based summary if desired.
    """

    if max_items <= 0:
        return ""
    lines: list[str] = []
    for message in messages:
        # Không chuẩn hóa trước: normalize_text sẽ gộp các dòng xuống hàng và làm dính các dòng summary.
        content = str(message.get("content", ""))
        for sentence in split_sentences(content):
            # Dòng summary cũ có dạng "- ..."; bỏ tiền tố để không lồng bullet.
            sentence = sentence.lstrip("-•* ").strip()
            if not sentence or sentence.endswith("?"):
                continue
            if len(sentence) > _SUMMARY_LINE_CHARS:
                sentence = sentence[: _SUMMARY_LINE_CHARS - 3].rstrip() + "..."
            if sentence not in lines:
                lines.append(sentence)
    if len(lines) > max_items:
        # Giữ các dòng giống thông tin người dùng trước (từ cũ đến mới), rồi mới đến các dòng khác (từ mới đến cũ).
        ranked = sorted(
            range(len(lines)),
            key=lambda i: (not _is_fact_like(lines[i]), i if _is_fact_like(lines[i]) else -i),
        )
        lines = [lines[i] for i in sorted(ranked[:max_items])]
    return "\n".join(f"- {line}" for line in lines)


@dataclass
class CompactMemoryManager:
    """TODO CP1: implement compact memory for long threads.

    Goal:
    - Keep recent messages in full
    - When the thread grows too large, move older content into a summary
    - Track how many compactions happened for benchmarking
    """

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        state = self._state(thread_id)
        state["messages"].append({"role": role, "content": content})
        self._compact_if_needed(state)

    def context(self, thread_id: str) -> dict[str, object]:
        state = self.state.get(thread_id)
        if state is None:
            return {"messages": [], "summary": "", "compactions": 0}
        return {
            "messages": [dict(message) for message in state["messages"]],
            "summary": state["summary"],
            "compactions": state["compactions"],
        }

    def compaction_count(self, thread_id: str) -> int:
        state = self.state.get(thread_id)
        return int(state["compactions"]) if state else 0

    def _state(self, thread_id: str) -> dict[str, object]:
        return self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})

    def _context_tokens(self, state: dict[str, object]) -> int:
        """Ước lượng toàn bộ context của thread: summary + mọi message đang giữ."""

        total = estimate_tokens(str(state["summary"]))
        for message in state["messages"]:
            total += estimate_tokens(str(message["content"]))
        return total

    def _compact_if_needed(self, state: dict[str, object]) -> None:
        messages = state["messages"]
        cut = len(messages) - self.keep_messages
        if cut <= 0 or self._context_tokens(state) <= self.threshold_tokens:
            return
        # Đưa summary cũ vào đầu đầu vào để các fact đã nén trước đó không bị mất.
        previous = [{"role": "summary", "content": str(state["summary"])}] if state["summary"] else []
        state["summary"] = summarize_messages(previous + messages[:cut])
        state["messages"] = messages[cut:]
        state["compactions"] = int(state["compactions"]) + 1
