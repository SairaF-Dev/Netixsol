"""Day 3 task 5: each of the 3 simulated multi-stage attacks must become exactly 1 incident.

Integration test: needs OpenSearch with the replayed data, scored alerts and incidents
(soc.pipeline.consumer -> soc.detection.scoring -> soc.correlation.correlate).
"""
import pytest
from opensearchpy import OpenSearch

from soc import config

os_ = OpenSearch(config.OPENSEARCH_URL, timeout=10)
try:
    ready = os_.indices.exists(index="payrah-incidents")
except Exception:
    ready = False
pytestmark = pytest.mark.skipif(not ready, reason="OpenSearch with payrah-incidents not available")


@pytest.fixture(scope="module")
def result():
    from eval.correlation_eval import evaluate
    return evaluate(os_)


@pytest.mark.parametrize("attack", ["A1", "A2", "A3"])
def test_attack_is_one_complete_incident(result, attack):
    r = result["per_attack"][attack]
    assert r["incidents"] == 1, f"{attack} split over {r['incidents']} incidents"
    assert r["completeness"] == 1.0
    assert r["priority"] in ("P1", "P2")


def test_no_incident_mixes_attacks(result):
    for inc in result["per_incident"]:
        assert inc["purity"] == 1.0, inc
