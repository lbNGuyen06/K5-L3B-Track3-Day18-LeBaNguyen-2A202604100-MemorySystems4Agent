from __future__ import annotations

import dataclasses
import json
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tabulate import tabulate

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _found_fraction(answer: str, expected: list[str]) -> float:
    """Tỷ lệ chuỗi kỳ vọng xuất hiện trong câu trả lời, sau khi chuẩn hóa NFC và casefold."""

    if not expected:
        return 0.0
    text = _norm(answer)
    hits = sum(1 for item in expected if _norm(item) in text)
    return hits / len(expected)


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Đọc danh sách conversation từ file JSON (UTF-8)."""

    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def recall_points(answer: str, expected: list[str]) -> float:
    """Điểm recall: 1 nếu đủ mọi chuỗi kỳ vọng, 0.5 nếu có một phần, 0 nếu không có hoặc không có chuỗi nào."""

    fraction = _found_fraction(answer, expected)
    if fraction == 1:
        return 1.0
    return 0.5 if fraction > 0 else 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Điểm chất lượng heuristic trong 0–5 = 5 × tỷ lệ chuỗi kỳ vọng có trong câu trả lời.

    Đây chỉ là đếm chuỗi, không phải đánh giá ngữ nghĩa; báo cáo cần nêu rõ giới hạn này.
    """

    return 5.0 * _found_fraction(answer, expected)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """TODO CP4: evaluate one agent over many conversations.

    Pseudocode:
    1. For each conversation: feed its turns, then immediately ask its recall questions.
    2. Track `agent tokens only`.
    3. Track `prompt tokens processed`.
    4. Give EVERY recall question its own fresh thread. Include those turns in token totals.
    5. Compute average recall and quality.
    6. Record memory file growth and compaction count.
    """

    users = sorted({conversation["user_id"] for conversation in conversations})
    sizes_before = {user: agent.memory_file_size(user) for user in users}
    threads: list[str] = []
    recall_scores: list[float] = []
    quality_scores: list[float] = []

    for conversation in conversations:
        user = conversation["user_id"]
        train_thread = f"train-{conversation['id']}"
        threads.append(train_thread)
        for turn in conversation["turns"]:
            agent.reply(user, train_thread, turn)
        for index, item in enumerate(conversation["recall_questions"]):
            # Mỗi câu recall dùng một thread mới, chưa có message nào.
            recall_thread = f"recall-{conversation['id']}-{index}"
            threads.append(recall_thread)
            answer = agent.reply(user, recall_thread, item["question"])["response"]
            expected = item["expected_contains"]
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(t) for t in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(t) for t in threads),
        recall_score=sum(recall_scores) / len(recall_scores) if recall_scores else 0.0,
        response_quality=sum(quality_scores) / len(quality_scores) if quality_scores else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(u) for u in users) - sum(sizes_before.values()),
        compactions=sum(agent.compaction_count(t) for t in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    """Trả về bảng markdown với đủ sáu cột của contract."""

    headers = [
        "Agent",
        "Agent tokens only",
        "Prompt tokens processed",
        "Cross-session recall",
        "Response quality",
        "Memory growth (bytes)",
        "Compactions",
    ]
    table = [
        [
            row.agent_name,
            row.agent_tokens_only,
            row.prompt_tokens_processed,
            f"{row.recall_score:.2f}",
            f"{row.response_quality:.2f}",
            row.memory_growth_bytes,
            row.compactions,
        ]
        for row in rows
    ]
    return tabulate(table, headers=headers, tablefmt="pipe")


def main() -> None:
    """TODO CP4: run both benchmark suites.

    Required benchmark sections:
    - Standard benchmark from `lab/raw-data/conversations.json`
    - Long-context stress benchmark from `lab/raw-data/advanced_long_context.json`

    Compare:
    - Baseline
    - Advanced

    Keep the same output columns as listed in README.md:
    - Agent tokens only
    - Prompt tokens processed
    - Cross-session recall
    - Response quality
    - Memory growth (bytes)
    - Compactions
    """

    root = Path(__file__).resolve().parents[2]
    config = load_config(root)
    suites = [
        ("Standard", root / "lab/raw-data/conversations.json"),
        ("Long-Context Stress", root / "lab/raw-data/advanced_long_context.json"),
    ]
    for title, path in suites:
        conversations = load_conversations(path)
        # Mỗi suite có state tạm riêng, nên lần chạy sau không dùng lại hồ sơ của lần trước.
        with tempfile.TemporaryDirectory() as tmp:
            suite_config = dataclasses.replace(config, state_dir=Path(tmp))
            baseline = BaselineAgent(suite_config, force_offline=True)
            advanced = AdvancedAgent(suite_config, force_offline=True)
            rows = [
                run_agent_benchmark("Baseline", baseline, conversations, suite_config),
                run_agent_benchmark("Advanced", advanced, conversations, suite_config),
            ]
        print(f"## {title}\n")
        print(format_rows(rows))
        print()


if __name__ == "__main__":
    main()
