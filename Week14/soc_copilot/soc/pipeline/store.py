"""OpenSearch storage: one index template for all payrah-* indices, and bulk writes."""
from __future__ import annotations

from opensearchpy import OpenSearch, helpers

from soc import config

TEMPLATE = {
    "index_patterns": ["payrah-*", "loadtest-*"],
    "template": {
        "settings": {"number_of_shards": 1, "number_of_replicas": 0, "refresh_interval": "2s"},
        "mappings": {
            "dynamic_templates": [
                {"ecs_ips": {"path_match": "*.ip", "mapping": {"type": "ip"}}},
                {"custom_ips": {"match": "*_ip", "mapping": {"type": "ip"}}},
                {"strings": {"match_mapping_type": "string",
                             "mapping": {"type": "keyword", "ignore_above": 1024}}},
            ],
            "properties": {
                "@timestamp": {"type": "date"},
                "message": {"type": "text"},
                "email": {"properties": {"subject": {"type": "text",
                                                      "fields": {"kw": {"type": "keyword"}}}}},
                "event": {"properties": {"created": {"type": "date"}, "ingested": {"type": "date"}}},
            },
        },
    },
}


def client() -> OpenSearch:
    return OpenSearch(config.OPENSEARCH_URL, timeout=60)


def setup(os_client: OpenSearch | None = None, reset: bool = False):
    c = os_client or client()
    c.indices.put_index_template(name="payrah", body=TEMPLATE)
    if reset:
        c.indices.delete(index="payrah-*", ignore_unavailable=True)


def bulk(c: OpenSearch, actions: list[dict]) -> int:
    ok, errors = helpers.bulk(c, actions, raise_on_error=False, request_timeout=120)
    if errors:
        print(f"  bulk: {len(errors)} errors, first: {str(errors[0])[:300]}")
    return ok
