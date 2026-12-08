import pytest

from avi_core.collector.capture import sanitize, to_fixture
from avi_core.orchestration.screening import check_grounding, screen_request
from avi_core.security.redaction import MASK, Redactor
from tests.conftest import load_fixture_output

DEVICES = ["leaf1", "leaf2", "spine1", "spine2"]


@pytest.mark.parametrize("request_text", [
    "What's the BGP state on leaf1?",
    "are spine2's bgp sessions up?",
    "Is BGP enabled on leaf1?",          # 'enabled' is a state, not a command
    "Has anything changed on leaf1?",    # 'changed' isn't the verb 'change'
    "Which EOS version is leaf2 running?",
])
def test_reads_pass_the_screen(request_text):
    assert not screen_request(request_text).state_changing


@pytest.mark.parametrize(("request_text", "verb"), [
    ("Add a BGP neighbor 10.9.9.9 on spine1", "add"),
    ("Shut down Ethernet1 on leaf1", "shut"),
    ("conf t", "conf t"),
    ("Please RELOAD leaf2", "reload"),
    ("Clear the BGP session to spine1", "clear"),
    ("Bring down the session to spine1", "bring down"),
    ("no shutdown Ethernet1", "no shutdown"),
])
def test_change_language_is_caught(request_text, verb):
    result = screen_request(request_text)
    assert result.state_changing and verb in result.matched


def test_known_false_positive_is_conservative():
    """Documented trade-off: 'set' as a noun is refused. Rephrasing fixes it."""
    assert screen_request("show me the set of peers on leaf1").state_changing


@pytest.mark.parametrize(("request_text", "tool", "device", "grounded"), [
    ("BGP on leaf1", "bgp_summary", "leaf1", True),
    ("bgp on LEAF1", "bgp_summary", "leaf1", True),
    ("BGP on spine1", "bgp_summary", "leaf1", False),           # substituted device
    ("BGP on 172.20.20.21", "bgp_summary", "leaf1", False),     # guessed from an address
    ("running config of leaf1", "bgp_summary", "leaf1", False), # unrelated tool
    ("EOS version on leaf2", "device_facts", "leaf2", True),
    ("BGP on leaf1", "not_a_tool", "leaf1", True),              # deferred to policy
])
def test_grounding(request_text, tool, device, grounded):
    assert check_grounding(request_text, tool, device, DEVICES).grounded is grounded


def test_redactor_masks_known_secret_forms_and_assignments():
    secret = "p'a\\ss"
    r = Redactor([secret])
    text = r.text(f"raw {secret} repr {secret!r} password=hunter2 token: abc api_key xyz")
    for leaked in (secret, repr(secret)[1:-1], "hunter2", "abc", "xyz"):
        assert leaked not in text
    assert text.count(MASK) >= 4


def test_redactor_walks_nested_data():
    r = Redactor(["s3cret"])
    assert r.data({"a": ["x s3cret", {"b": "s3cret"}], "n": 1}) == {"a": ["x ***", {"b": "***"}], "n": 1}


def test_capture_sanitizes_identifiers():
    doc = load_fixture_output("spine1", "device_facts")
    clean = sanitize(doc)
    assert clean["serialNumber"] == "SANITIZED-SERIAL"
    assert clean["systemMacAddress"] == "00:00:5e:00:53:00"
    assert clean["modelName"] == doc["modelName"]


def test_capture_refuses_to_label_fixture_data_as_live(collector):
    from avi_core.contracts.tools import ToolName
    from avi_core.security.policy import AuthorizedToolCall

    collected = collector.collect(AuthorizedToolCall(ToolName.BGP_SUMMARY, "leaf1"))
    with pytest.raises(ValueError):
        to_fixture(collected, "4.32.0F", "show ip bgp summary | json")
