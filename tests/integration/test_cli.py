import json

import pytest

from avi_core.config import Settings
from avi_core.presentation import cli


@pytest.fixture(autouse=True)
def offline_env(tmp_path, monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)  # ignore a developer's own .env
    monkeypatch.setenv("AVI_COLLECTOR_BACKEND", "fixture")
    monkeypatch.setenv("AVI_EVIDENCE_DB", str(tmp_path / "evidence.db"))
    monkeypatch.chdir(tmp_path)  # paths must resolve against the project, not the CWD


def test_observe_prints_fixture_warning(capsys):
    assert cli.main(["observe", "--device", "leaf1", "--tool", "bgp_summary"]) == 0
    out = capsys.readouterr().out
    assert "NOT a live device observation" in out
    assert "2/2 established" in out


def test_observe_rejection_exit_code(capsys):
    assert cli.main(["observe", "--device", "leaf9", "--tool", "bgp_summary"]) == 2
    assert "DENIED" in capsys.readouterr().out


def test_json_output_and_show_run(capsys):
    assert cli.main(["--json", "observe", "--device", "spine1", "--tool", "device_facts"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert cli.main(["show-run", result["run_id"]]) == 0
    records = json.loads(capsys.readouterr().out)
    assert records["observations"][0]["evidence_id"] == result["evidence_id"]


def test_pyats_backend_without_credentials_is_a_config_error(monkeypatch, capsys):
    monkeypatch.setenv("AVI_COLLECTOR_BACKEND", "pyats")
    monkeypatch.delenv("AVI_DEVICE_USERNAME", raising=False)
    monkeypatch.delenv("AVI_DEVICE_PASSWORD", raising=False)
    assert cli.main(["observe", "--device", "leaf1", "--tool", "bgp_summary"]) == 1
    assert "AVI_DEVICE_USERNAME" in capsys.readouterr().err


def test_bad_inventory_is_a_clean_config_error(tmp_path, monkeypatch, capsys):
    bad = tmp_path / "inv.yaml"
    bad.write_text("- nope\n")
    monkeypatch.setenv("AVI_INVENTORY_PATH", str(bad))
    assert cli.main(["observe", "--device", "leaf1", "--tool", "bgp_summary"]) == cli.EXIT_CONFIG_ERROR
    assert "can't load inventory" in capsys.readouterr().err


def test_tampered_evidence_exits_with_integrity_code(tmp_path, monkeypatch, capsys):
    import sqlite3

    assert cli.main(["--json", "observe", "--device", "leaf1", "--tool", "bgp_summary"]) == 0
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    db = sqlite3.connect(tmp_path / "evidence.db")
    db.execute("DROP TRIGGER observations_no_update")
    db.execute("UPDATE observations SET payload_json = '{}'")
    db.commit()
    db.close()
    assert cli.main(["show-run", run_id]) == cli.EXIT_INTEGRITY_ERROR
    assert "INTEGRITY" in capsys.readouterr().err


def test_control_characters_from_untrusted_text_are_neutralised():
    from avi_core.contracts.tools import ToolProposal
    from avi_core.orchestration.workflow import RunResult

    proposal = ToolProposal(request_class="unsupported", reason="\x1b[2Jcleared screen")
    out = cli.render(RunResult("run-x", "unsupported", "\x1b]0;pwned\x07", "model", proposal=proposal))
    assert "\x1b" not in out and "\x07" not in out
