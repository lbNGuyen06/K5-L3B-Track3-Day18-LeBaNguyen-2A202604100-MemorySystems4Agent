from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import LabConfig, load_config
from memory_store import UserProfileStore, extract_profile_updates


def make_config(tmp_path: Path) -> LabConfig:
    """Config cách ly: state nằm trong tmp_path, ngưỡng compact thấp để nén xảy ra sớm."""

    return dataclasses.replace(
        load_config(),
        state_dir=tmp_path / "state",
        compact_threshold_tokens=120,
        compact_keep_messages=4,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(make_config(tmp_path).state_dir / "profiles")
    assert store.read_text("lan") == ""
    assert store.file_size("lan") == 0

    path = store.write_text("lan", "# User.md\n- Nơi ở hiện tại: Huế\n")
    assert path.name == "User.md" and path.is_file()
    assert store.edit_text("lan", "Huế", "Đà Lạt") is True
    assert store.edit_text("lan", "Cần Thơ", "Vinh") is False
    assert store.read_text("lan") == "# User.md\n- Nơi ở hiện tại: Đà Lạt\n"
    assert store.file_size("lan") == path.stat().st_size
    assert store.read_text("khoa") == ""
    with pytest.raises(ValueError):
        store.path_for("../outside")


def test_compact_trigger(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("lan", "long", "Mình tên là Lan Anh.")
    assert agent.compaction_count("long") == 0
    for index in range(10):
        agent.reply("lan", "long", f"Ghi chú kỹ thuật số {index}: " + "hệ thống cần theo dõi log. " * 10)

    context = agent.compact_memory.context("long")
    assert agent.compaction_count("long") > 0
    assert len(context["messages"]) == 4
    assert "số 9" in context["messages"][-2]["content"]
    assert "Lan Anh" in context["summary"]
    assert agent.compaction_count("other") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    question = "Mình tên gì, đang ở đâu và làm nghề gì?"
    lesson = "Mình tên là Lan Anh. Mình đang sống ở Nha Trang và làm kỹ sư dữ liệu."
    baseline = BaselineAgent(config, force_offline=True)
    AdvancedAgent(config, force_offline=True).reply("lan", "first", lesson)
    baseline.reply("lan", "first", lesson)

    # Instance mới, thread mới: chỉ hồ sơ trên đĩa mới giữ được fact.
    answer = AdvancedAgent(config, force_offline=True).reply("lan", "second", question)["response"]
    for fact in ("Lan Anh", "Nha Trang", "kỹ sư dữ liệu"):
        assert fact in answer
        assert fact not in baseline.reply("lan", "second", question)["response"]


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for index in range(30):
        message = f"Đoạn {index}: " + "bối cảnh dài về một hệ thống phần mềm. " * 10
        baseline.reply("lan", "long", message)
        advanced.reply("lan", "long", message)

    assert advanced.compaction_count("long") > 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long") / 2


# Các ca ngoài dataset: câu không được tạo ra fact.
@pytest.mark.parametrize(
    "message",
    [
        "Mình muốn làm một cái bánh.",
        "Mình làm bài tập này mãi chưa xong.",
        "Mình muốn làm bác sĩ.",
        "Nếu mình sống ở Đà Nẵng thì sẽ vui.",
        "Bạn nên uống nước đi.",
        "Hôm nay mình ăn cơm.",
        "Mình thích bạn.",
        "Bạn mình tên là Hùng.",
        "Đồng nghiệp mình đang sống ở Huế.",
        "Mình ra Hà Nội công tác hai ngày.",
        "Cái khó là đừng làm hồ sơ quá dài.",
        "Mình đang sống ở Huế à?",
    ],
)
def test_noise_does_not_create_facts(message: str) -> None:
    assert extract_profile_updates(message) == {}


@pytest.mark.parametrize(
    "message,expected",
    [
        ("Tôi là giáo viên.", {"profession": "giáo viên"}),
        ("Mình đã chuyển vào Cần Thơ.", {"location": "Cần Thơ"}),
        ("Mình đang ở Vinh chứ không còn ở Huế.", {"location": "Vinh"}),
        ("Thức uống ưa thích của mình là trà đào.", {"favorite_drink": "trà đào"}),
        ("Mình thích ăn bún chả.", {"favorite_food": "bún chả"}),
        ("Tôi nuôi một con mèo tên Mướp.", {"pet": "mèo tên Mướp"}),
    ],
)
def test_extracts_facts_outside_dataset(message: str, expected: dict[str, str]) -> None:
    assert extract_profile_updates(message) == expected


def test_list_facts_accumulate_across_turns(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("lan", "one", "Mình thích Rust.")
    agent.reply("lan", "one", "Mình cũng quan tâm đến Kubernetes.")
    answer = agent.reply("lan", "two", "Mình quan tâm đến gì?")["response"]
    assert "Rust" in answer and "Kubernetes" in answer
