"""Answer customer chat on the tracking page with the Day 4 delivery agent, using the live order.

The live order in Redis is mapped to the record shape the agent's tools read, so the agent's
routing, LLM phrasing and grounding check all work unchanged. If the full agent stack is not
installed (the lean real-time image has no PostGIS driver or Gemini SDK), the customer gets the
agent's standard status reply, with the same wording.
"""

from __future__ import annotations

import logging
from typing import Any

from raftar.agents.plain_status import STATUS_PLAIN

log = logging.getLogger("live_agent")

# Live dispatch states -> the four statuses the agent knows.
TO_AGENT_STATUS = {
    "PENDING": "PREPARING_AT_HUB",
    "ASSIGNED": "PREPARING_AT_HUB",
    "PICKED_UP": "EN_ROUTE_WITH_RIDER",
    "HELD_COD": "HELD_FOR_COD_CONFIRMATION",
    "DELIVERED": "DELIVERED",
}


def to_agent_record(o: dict[str, Any], area_name: str) -> dict[str, Any]:
    st = TO_AGENT_STATUS.get(o.get("status", ""), "PREPARING_AT_HUB")
    p50 = float(o.get("live_p50") or o.get("eta_p50") or 0)
    p90 = float(o.get("live_p90") or o.get("eta_p90") or 0)
    banner = o.get("live_banner") or o.get("eta_banner") or ""
    return {
        "order_id": int(o["order_id"]),
        "status_code": st,
        "hub_id": o.get("hub_id", ""),
        "rider_id": o.get("rider_id", ""),
        "area_name": area_name,
        "road_distance_km": float(o.get("road_km") or 0),
        "eta_p50_mins": 0.0 if st == "DELIVERED" else round(p50, 1),
        "eta_p90_mins": 0.0 if st == "DELIVERED" else round(p90, 1),
        "eta_range_banner": "Delivered" if st == "DELIVERED" else banner,
        "payment_method": "COD" if o.get("payment_method", "").upper() == "COD" else "Prepaid",
        "order_value_pkr": int(float(o.get("order_value_pkr") or 0)),
        "address_confidence": float(o.get("address_confidence") or 0.8),
        "scheduled_slot": "Immediate Standard",
        "cod_confirmed": st != "HELD_FOR_COD_CONFIRMATION",
    }


def standard_reply(rec: dict[str, Any]) -> str:
    oid, st = rec["order_id"], rec["status_code"]
    if st == "DELIVERED":
        return f"Aap ka order #{oid} ({rec['area_name']}) deliver ho chuka hai. RaftarExpress ka shukriya!"
    if st == "HELD_FOR_COD_CONFIRMATION":
        return (f"Aap ka order #{oid} (PKR {rec['order_value_pkr']}, cash on delivery) aap ki confirmation ka "
                "intezar kar raha hai. Confirm hote hi bhej diya jaye ga.")
    return f"Aap ka order #{oid}: {STATUS_PLAIN[st]}. Andazan {rec['eta_range_banner']} mein pohanch jaye ga."


class LiveAgentBridge:
    def __init__(self) -> None:
        self.agent = None
        try:
            from raftar.agents.delivery_agent import UrduLishDeliveryAgent

            class _LiveAgent(UrduLishDeliveryAgent):
                def _seed_live_orders_from_postgis(self) -> dict:  # orders come from Redis, one at a time
                    return {}

            self.agent = _LiveAgent(enable_llm=True)
            log.info("live chat uses the Day 4 agent (LLM %s)", "on" if self.agent._client else "off")
        except Exception as exc:  # noqa: BLE001 - lean image: no agent stack
            log.info("live chat uses standard replies (%s)", type(exc).__name__)

    @property
    def mode(self) -> str:
        if self.agent is None:
            return "standard"
        return "agent+llm" if self.agent._client is not None else "agent"

    def answer(self, message: str, rec: dict[str, Any]) -> dict[str, Any]:
        if self.agent is None:
            return {"reply": standard_reply(rec), "tool": "get_order_status_and_eta", "written_by": "standard"}
        self.agent._live_orders = {rec["order_id"]: dict(rec)}
        res = self.agent.handle_message(message, explicit_order_id=rec["order_id"])
        after = self.agent._live_orders.get(rec["order_id"], {})
        return {
            "reply": res.reply_urdulish,
            "tool": res.tool_called,
            "written_by": "assistant" if res.used_llm else "standard",
            "grounded": res.hallucination_check_passed,
            "llm_verdict": res.llm_verdict,
            "cod_confirmed_now": rec["status_code"] == "HELD_FOR_COD_CONFIRMATION" and after.get("cod_confirmed", False),
            "prepay": after.get("payment_method") == "JazzCash_Prepaid",
        }
