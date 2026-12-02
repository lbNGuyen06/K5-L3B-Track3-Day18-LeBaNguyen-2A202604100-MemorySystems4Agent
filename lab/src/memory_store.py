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


# Triết lý trích fact: thà bỏ sót còn hơn ghi sai. Field chỉ được lưu khi câu khớp một mẫu rõ ràng.

# Mệnh đề phủ định/đính chính: không lấy giá trị từ đó.
_NEGATION = re.compile(r"\b(?:không|chưa|chẳng|đừng|hết)\b", re.IGNORECASE)
# Nhiễu (nơi đi họp, công tác, du lịch).
_NOISE = re.compile(r"đi họp|nơi đi|công tác|du lịch|bay ra|ghé")
# Giả định, dự định, mong muốn: chưa phải sự thật.
_UNCERTAIN = re.compile(r"\b(?:nếu|giả sử|muốn|định|sẽ|ước|cân nhắc|hay là|có lẽ)\b", re.IGNORECASE)
# Câu nói về người khác.
_THIRD_PARTY = re.compile(
    r"\b(?:bạn (?:mình|tôi|thân|gái|trai)|đồng nghiệp (?:mình|tôi)|(?:anh|chị|em|bố|mẹ|sếp|vợ|chồng) (?:mình|tôi))\b",
    re.IGNORECASE,
)
_CLAUSE_SPLIT = re.compile(r"[,;:]|\s+(?:và|nhưng|chứ|còn(?= mình| tôi)|mà)\s+", re.IGNORECASE)

# Chủ ngữ ngôi thứ nhất (hoặc lược chủ ngữ) đứng trước động từ.
_SUBJECT = r"^(?:(?:à|giờ|hiện|hiện tại|bây giờ|từ tuần này|dạo này|thực ra)\s+)*(?:(?:mình|tôi)\s+)?(?:(?:đang|vẫn|hiện|giờ|cũng|còn|thường|hay)\s+)*"

_NAME = re.compile(
    r"(?:^|\b(?:chào bạn|xin chào)\s+)(?:(?:mình|tôi)\s+tên(?:\s+là)?|tên\s+(?:của\s+)?(?:mình|tôi)(?:\s+là)?|tên(?:\s+là)?)\s+(.+)",
    re.IGNORECASE,
)

# Địa danh chỉ được nhận khi đứng ngay sau cụm chỉ nơi ở.
_LOCATION_PREFIX = re.compile(
    r"(?:\b(?:sống|ở)(?:\s+tại)?|\bchuyển\s+(?:đến|tới|về|vào|ra|sang)(?:\s+sống\s+ở)?"
    r"|\bnơi ở(?:\s+hiện tại)?(?:\s+(?:là|đã cập nhật từ .+ sang))?)\s+(?:thành phố\s+)?$",
    re.IGNORECASE,
)

# Nghề nghiệp: phải chứa một danh từ chỉ vai trò. Danh sách này là giới hạn của heuristic.
_ROLE_EN = r"(?:engineer|developer|manager|designer|analyst|scientist|researcher|architect|consultant|tester|intern)"
_ROLE_VI = r"(?:kỹ sư|lập trình viên|giáo viên|giảng viên|bác sĩ|y tá|sinh viên|kế toán|luật sư|nhà báo|kiến trúc sư)"
_ROLE_STOP = r"(?:cho|ở|tại|và|nữa|nhé|rồi|của|từ|để|chứ|nhưng|trong|với)"
_ROLE = rf"((?:[A-Za-z][\w-]*\s+){{0,2}}{_ROLE_EN}\b|{_ROLE_VI}(?:\s+(?!{_ROLE_STOP}\b)\w+){{0,3}})"
_PROFESSION = re.compile(
    rf"(?:\blàm(?:\s+nghề)?|\bnghề(?:\s+nghiệp)?(?:\s+(?:hiện tại|của mình|của tôi|thì|vẫn))*\s+là"
    rf"|\bchuyển\s+sang(?:\s+làm)?|\b(?:mình|tôi)\s+(?:(?:đang|vẫn|hiện|giờ)\s+)*là)\s+(?:một\s+)?{_ROLE}",
    re.IGNORECASE,
)

_VALUE_TAIL = re.compile(r"\s+(?:như cũ|nhé|nha|nữa|lắm|nhất|mỗi ngày)\b.*$", re.IGNORECASE)
_FAVORITE = r"(?:\s+(?:yêu thích|ưa thích))?(?:\s+của\s+(?:mình|tôi))?\s+là\s+(.+)"
_DRINK = (
    re.compile(rf"\b(?:đồ|thức) uống{_FAVORITE}", re.IGNORECASE),
    re.compile(_SUBJECT + r"(?:(?<=vẫn )|(?<=thường )|(?<=hay )|thích\s+)uống\s+(.+)", re.IGNORECASE),
)
_FOOD = (
    re.compile(rf"\bmón(?:\s+ăn)?(?:\s+ruột)?{_FAVORITE}", re.IGNORECASE),
    re.compile(_SUBJECT + r"thích\s+ăn\s+(.+)", re.IGNORECASE),
)
_PET = (re.compile(_SUBJECT + r"nuôi\s+(?:(?:một|con|bé|chú)\s+)*(.+)", re.IGNORECASE),)

# Mối quan tâm kỹ thuật: chỉ giữ các mục có từ khoá kỹ thuật ("mình thích bạn" không được lưu).
_INTEREST = re.compile(r"\b(?:mình|tôi)\s+(?:(?:vẫn|còn|cũng|đang|rất)\s+)*(?:thích|quan tâm(?:\s+nhiều)?\s+(?:đến|tới))\s+(.+)", re.IGNORECASE)
_TECH = re.compile(
    r"\b(?:python|java|rust|golang|sql|ai|ml|mlops|devops|llm|rag|agent|data|dữ liệu|cloud|kubernetes|docker|memory|benchmark|backend|frontend)\b",
    re.IGNORECASE,
)

# Style trả lời: chuẩn hoá thành các thuộc tính để gộp được qua nhiều lượt.
_STYLE_TOPIC = re.compile(r"\b(?:trả lời|style|bullet)\b", re.IGNORECASE)
_STYLE_CUE = re.compile(r"\b(?:muốn|thích|ưu tiên|hãy|nên|giữ)\b", re.IGNORECASE)
_STYLE_ATTRIBUTES = (
    (re.compile(r"\b(?:ngắn|gọn)\b"), "ngắn gọn"),
    (re.compile(r"\b(?:chi tiết|dài hơn)\b"), "chi tiết"),
    (re.compile(r"\bcấu trúc\b"), "có cấu trúc"),
    (re.compile(r"\bví dụ thực\b"), "có ví dụ thực tế"),
    (re.compile(r"trade-off"), "nêu trade-off"),
)
_BULLET = re.compile(r"(?:\b(\d+)\s+)?\bbullet\b")
_LIST_FIELDS = ("interests", "response_style")


def _clean(value: str) -> str:
    return _VALUE_TAIL.sub("", value).strip(" .!?,;:")


# Câu yêu cầu nhắc lại thông tin, dù không có dấu hỏi: không được trích thành fact mới.
_REQUEST_CUES = ("nhắc lại", "nhắc giúp", "tóm tắt", "là gì", "là ai", "ở đâu", "đâu mới", "nhớ không", "thế nào")


def is_question_text(text: str) -> bool:
    """True nếu câu là câu hỏi hoặc yêu cầu nhắc lại (có dấu hỏi hoặc có cụm yêu cầu)."""

    lowered = text.casefold()
    return "?" in text or any(cue in lowered for cue in _REQUEST_CUES)


def merge_facts(old: dict[str, str], new: dict[str, str]) -> dict[str, str]:
    """Gộp fact mới vào fact cũ: field đơn thì ghi đè, field danh sách thì hợp nhất."""

    merged = dict(old)
    for key, value in new.items():
        if key not in _LIST_FIELDS or key not in merged:
            merged[key] = value
            continue
        items = [item for item in merged[key].split(", ") if item]
        for item in value.split(", "):
            # Giá trị mới thay cho giá trị đối lập hoặc cùng loại.
            if item == "ngắn gọn":
                items = [i for i in items if i != "chi tiết"]
            elif item == "chi tiết":
                items = [i for i in items if i != "ngắn gọn"]
            elif item.endswith("bullet"):
                if item == "bullet" and any(i.endswith("bullet") for i in items):
                    continue
                items = [i for i in items if not i.endswith("bullet")]
            if item.casefold() not in (i.casefold() for i in items):
                items.append(item)
        merged[key] = ", ".join(items[-8:])
    return merged


def _style_facts(sentence: str) -> dict[str, str]:
    if not (_STYLE_TOPIC.search(sentence) and _STYLE_CUE.search(sentence)):
        return {}
    items: list[str] = []
    for clause in _CLAUSE_SPLIT.split(sentence.casefold()):
        if _NEGATION.search(clause):
            continue
        bullet = _BULLET.search(clause)
        if bullet:
            items.append(f"{bullet.group(1)} bullet" if bullet.group(1) else "bullet")
        items.extend(label for pattern, label in _STYLE_ATTRIBUTES if pattern.search(clause))
    return {"response_style": ", ".join(dict.fromkeys(items))} if items else {}


def _interest_facts(sentence: str) -> dict[str, str]:
    match = _INTEREST.search(sentence)
    if not match or _NEGATION.search(sentence[: match.start(1)]):
        return {}
    items = [_clean(item) for item in re.split(r",|\s+và\s+", match.group(1))]
    # Mục dài thường là cả một mệnh đề chứ không phải tên chủ đề.
    items = [item for item in items if _TECH.search(item) and len(item.split()) <= 4]
    return {"interests": ", ".join(dict.fromkeys(items))} if items else {}


def _clause_facts(clause: str) -> dict[str, str]:
    """Lấy các field đơn (tên, nơi ở, nghề, đồ uống, món ăn, thú cưng) từ một mệnh đề khẳng định."""

    facts: dict[str, str] = {}
    name = _NAME.search(clause)
    if name:
        words: list[str] = []
        for word in name.group(1).split()[:5]:
            if not word[0].isupper():
                break
            words.append(word)
        if words:
            facts["name"] = _clean(" ".join(words))
    for location, start in find_known_locations(clause):
        if _LOCATION_PREFIX.search(clause[:start]):
            facts["location"] = location
    profession = _PROFESSION.search(clause)
    if profession:
        facts["profession"] = _clean(profession.group(1))
    for key, patterns in (("favorite_drink", _DRINK), ("favorite_food", _FOOD), ("pet", _PET)):
        for pattern in patterns:
            match = pattern.search(clause)
            if match and _clean(match.group(1)):
                facts[key] = _clean(match.group(1))
                break
    return facts


def extract_profile_updates(message: str) -> dict[str, str]:
    """Trích fact ổn định từ message của người dùng (field: xem `PROFILE_FIELDS`).

    Bỏ qua câu hỏi, câu giả định/dự định, câu đùa, nơi đi họp và chuyện của người khác.
    Fact xuất hiện sau trong cùng message đính chính fact trước.
    """

    facts: dict[str, str] = {}
    # Không normalize trước khi tách câu, để giữ ranh giới xuống dòng.
    for sentence in split_sentences(message):
        sentence = normalize_text(sentence)
        if is_question_text(sentence):
            continue
        facts = merge_facts(facts, _style_facts(sentence))
        if _THIRD_PARTY.search(sentence):
            continue
        clauses = [clause.strip(" .!") for clause in _CLAUSE_SPLIT.split(sentence)]
        # Câu đùa: bỏ mọi mệnh đề từ đầu câu đến hết mệnh đề cuối cùng có chữ "đùa".
        joke_end = max((i for i, c in enumerate(clauses) if "đùa" in c.casefold()), default=-1)
        if re.search(r"\bnếu\b", sentence, re.IGNORECASE):
            continue
        if joke_end < 0:
            facts = merge_facts(facts, _interest_facts(sentence))
        for clause in clauses[joke_end + 1 :]:
            if not clause or _NOISE.search(clause.casefold()):
                continue
            if _NEGATION.search(clause) or _UNCERTAIN.search(clause):
                continue
            facts = merge_facts(facts, _clause_facts(clause))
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
