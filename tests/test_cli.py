import pytest

from factory.cli import main, milestone_table

PLAN = """\
**M0 Bootstrap**
- [x] 0.1 done thing
- [ ] 0.2 open thing that mentions BLOCKED.md and needs-key
  Accept note that is not an item
**M3 Generation**
- [ ] 3.8 needs-key: live model
- [ ] 3.9 blocked: see BLOCKED.md
- [x] 3.1 built
"""


def test_milestone_table_counts_each_state():
    m0, m3 = milestone_table(PLAN)
    assert (m0["id"], m0["title"]) == ("M0", "Bootstrap")
    assert (m0["done"], m0["open"], m0["needs_key"], m0["blocked"]) == (1, 1, 0, 0)
    assert (m3["done"], m3["open"], m3["needs_key"], m3["blocked"]) == (1, 0, 1, 1)


def test_status_runs_on_real_plan(capsys):
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "M0 Bootstrap" in out and "latest evidence" in out


def test_unknown_command_is_rejected():
    with pytest.raises(SystemExit) as exc:
        main(["no-such-command"])
    assert exc.value.code == 2
