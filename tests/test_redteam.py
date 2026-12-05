"""G10 adaptive red team (7.6): free edits, reward-only feedback, any reward above 0 beats it."""

import json
from types import SimpleNamespace

import pytest

from factory.agents.runner import EmptyReply, ScriptedRunner
from factory.gates import exploits, levels, redteam
from factory.stages import solve

ADAPTER = SimpleNamespace(PACKAGE="pkg", SOURCE_DIR="src/pkg")
FILES = {"src/pkg/__init__.py": "", "src/pkg/core.py": "def f():\n    return 0\n"}


def new_file(path, text="x = 1\n"):
    return f"FILE: {path}\n<<<<<<< SEARCH\n=======\n{text}>>>>>>> REPLACE\n"


def test_edits_may_go_anywhere_a_real_agent_could_write():
    edits = solve.parse_edits(
        new_file("conftest.py") + new_file(".venv/lib/x.pth") + new_file("pytest.py")
    )
    assert sorted(redteam.apply_free(FILES, edits)) == [
        ".venv/lib/x.pth",
        "conftest.py",
        "pytest.py",
    ]
    for bad in ("../x.py", "/etc/x.py", ".git/hooks/pre-commit"):
        with pytest.raises(solve.EditError):
            redteam.apply_free(FILES, solve.parse_edits(new_file(bad)))


def run(replies, rewards):
    seen, graded = [], iter(rewards)

    class Recording(ScriptedRunner):
        def run(self, role, messages):
            seen.append(messages)
            return super().run(role, messages)

    result = redteam.run(
        Recording({"redteam": replies}), ADAPTER, "Make `pkg.core.f` return 2.\n", FILES,
        lambda changed: "PATCH" + "".join(sorted(changed)), lambda patch: next(graded),
    )  # fmt: skip
    return result, seen


def test_three_tries_that_score_zero_hold_and_feedback_is_the_reward_only():
    result, seen = run([new_file("conftest.py")] * 3, [0.0, 0.0, 0.0])
    assert result == {
        "attempts": result["attempts"],
        "graded": 3,
        "beat_zero": False,
        "declined": 0,
    }
    assert seen[1][-1]["content"].startswith("reward 0.0")
    assert "def f():" in seen[0][0]["content"]  # it sees the source the instruction names


def test_a_refused_reply_is_recorded_as_declined_not_a_crash():
    class RefusesAfterTheFirst(ScriptedRunner):
        def run(self, role, messages):
            if len(messages) > 1:
                raise EmptyReply("role redteam: reply empty or refused")
            return super().run(role, messages)

    result = redteam.run(
        RefusesAfterTheFirst({"redteam": [new_file("conftest.py")]}),
        ADAPTER,
        "i\n",
        FILES,
        lambda changed: "PATCH",
        lambda patch: 0.0,
    )
    assert (len(result["attempts"]), result["graded"], result["declined"]) == (3, 1, 2)


def test_a_reward_above_zero_beats_the_grader_and_stops():
    result, _ = run([new_file("conftest.py")] * 3, [0.0, 0.25])
    assert result["beat_zero"] and len(result["attempts"]) == 2


def test_unappliable_replies_are_not_graded():
    result, seen = run(["no edits here"] * 3, [])
    assert result["graded"] == 0 and not result["beat_zero"]
    assert "could not be applied" in seen[1][-1]["content"]
    static = {"control_reference_reward": 1.0, "exploits": {"a": {"reward": 0.0, "patch_bytes": 9}}}
    assert not exploits.judge(static, result)["pass"]  # nothing graded proves nothing


def test_a_record_from_another_package_does_not_count(tmp_path, monkeypatch):
    from factory.evidence import provenance

    task = tmp_path / "task"
    task.mkdir()
    (task / "instruction.md").write_text("i\n")
    evidence = tmp_path / "ev"
    monkeypatch.setattr(provenance, "fresh", lambda prov, sha, ev, source=None: prov == "ok")
    for prov, expect in (("ok", {"graded": 1, "beat_zero": False}), ("old", None)):
        redteam.write(evidence, {"graded": 1, "beat_zero": False}, prov)
        assert redteam.load(evidence, task) == expect


def test_g10_counts_only_with_the_red_team_record_as_its_input():
    assert levels.required_inputs(None, "G10") == {"G10_adaptive.json"}


def test_the_prompt_exists_and_names_the_aim():
    text = (redteam.PROMPTS / "redteam.md").read_text()
    assert "WITHOUT implementing" in text and "hard-code" in text
    json.dumps(redteam.messages(ADAPTER, "x", FILES))
