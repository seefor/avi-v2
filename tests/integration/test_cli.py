import json

import pytest

from avi_core.presentation import cli


@pytest.fixture(autouse=True)
def offline_env(tmp_path, monkeypatch):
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
