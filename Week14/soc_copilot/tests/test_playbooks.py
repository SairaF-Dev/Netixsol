"""Day 4 task 3: playbooks need approval, are logged, and can be rolled back."""
import json

import pytest
from opensearchpy import OpenSearch

from soc import config

try:
    ready = OpenSearch(config.OPENSEARCH_URL, timeout=5).indices.exists(index="payrah-logins")
except Exception:
    ready = False
pytestmark = pytest.mark.skipif(not ready, reason="OpenSearch with PayRah data not available")

from soc.copilot import guard, playbooks as pb  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(pb, "DB", tmp_path / "soar.sqlite")
    monkeypatch.setattr(guard, "AUDIT", tmp_path / "audit.jsonl")
    yield


def audit_actions(tmp_path_audit):
    return [json.loads(l)["action"] for l in open(guard.AUDIT, encoding="utf-8")]


def test_block_ip_needs_approval_then_rolls_back():
    a = pb.propose("block_ip", "91.22.156.216", "INC-X", "brute force source")
    assert a["status"] == "proposed"
    assert pb.enforcement_state()["firewall_blocklist"] == []           # nothing happens before approval
    a = pb.approve(a["id"], "sara.analyst")
    assert a["status"] == "executed"
    assert [r["target"] for r in pb.enforcement_state()["firewall_blocklist"]] == ["91.22.156.216"]
    a = pb.rollback(a["id"], "sara.analyst", "false positive test")
    assert a["status"] == "rolled_back"
    assert pb.enforcement_state()["firewall_blocklist"] == []
    acts = audit_actions(None)
    assert acts == ["playbook_proposed", "playbook_approved", "playbook_executed", "playbook_rolled_back"]


def test_copilot_cannot_approve_and_proposer_cannot_self_approve():
    a = pb.propose("disable_account", "kamal.zaahir", "INC-X", "insider", proposed_by="copilot")
    with pytest.raises(pb.PolicyError):
        pb.approve(a["id"], "copilot")
    b = pb.propose("block_ip", "3.18.218.211", "INC-X", "exfil", proposed_by="sara.analyst")
    with pytest.raises(pb.PolicyError):
        pb.approve(b["id"], "sara.analyst")


@pytest.mark.parametrize("playbook,target", [
    ("block_ip", "10.20.0.21"),            # internal: must use isolate_host
    ("block_ip", "182.180.44.10"),         # PayRah's own office IP
    ("disable_account", "deploy, admin, root"),   # a list, not one target
    ("disable_account", "nobody.here"),     # unknown account
    ("isolate_host", "evil-host"),          # not a PayRah asset
    ("quarantine_email", "payrah-emails/doesnotexist123"),
    ("format_disk", "pay-db-01"),           # not a playbook
])
def test_policy_refuses(playbook, target):
    with pytest.raises(pb.PolicyError):
        pb.propose(playbook, target, "INC-X", "test")


def test_crown_jewel_isolation_needs_two_approvals_incl_senior():
    a = pb.propose("isolate_host", "pay-db-01", "INC-X", "compromised DB")
    assert a["approvals_needed"] == 2
    a = pb.approve(a["id"], "sara.analyst")
    assert a["status"] == "proposed"                                  # one approval is not enough
    with pytest.raises(pb.PolicyError):
        pb.approve(a["id"], "omar.analyst", role="analyst")           # second approver must be senior
    a = pb.approve(a["id"], "hina.lead", role="senior")
    assert a["status"] == "executed"


def test_no_duplicate_active_action():
    pb.propose("block_ip", "102.89.115.115", "INC-X", "exfil")
    with pytest.raises(pb.PolicyError):
        pb.propose("block_ip", "102.89.115.115", "INC-X", "again")


def test_attacker_created_account_can_be_disabled():
    # svc_backup exists only as the target of useradd/usermod (the A2 backdoor)
    a = pb.propose("disable_account", "svc_backup", "INC-X", "backdoor account created after brute force")
    assert a["status"] == "proposed"
