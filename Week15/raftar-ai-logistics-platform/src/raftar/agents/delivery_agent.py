"""Task 4: Grounded UrduLish Customer Delivery Agent with Strict Zero-Hallucination Verifier."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any
from google import genai
from google.genai import types
import pandas as pd
from sqlalchemy import text

from raftar.address.geocoder import HybridLahoreGeocoder
from raftar.address.llm_parser import heuristic_parse_address
from raftar.address.normalizer import normalize_address
from raftar.config import settings
from raftar.db import get_psycopg_conn, get_sqlalchemy_engine
from raftar.ml.eta_quantile import format_customer_eta_range

# Canonical status codes -> allowed keywords so LLM can NEVER claim an ungrounded status!
# English and Roman-Urdu phrasings of each status, so a reply cannot claim a status the record does not hold.
_SAYS_DELIVERED = [r"\bdelivered\b", r"\bdeliver\s+ho\s+(?:gaya|gya|chuka|chuki)\b", r"\bpohanch\s+(?:gaya|gya|chuka|chuki)\b",
                   r"\bmil\s+(?:gaya|chuka)\b"]
_SAYS_EN_ROUTE = [r"\bon\s+the\s+way\b", r"\braste\s+mein\b", r"\bnikal\s+(?:gaya|chuka|chuki)\b", r"\bout\s+for\s+delivery\b"]
_SAYS_PREPARING = [r"\bpreparing\b", r"\btayyar\s+ho\s+raha\b", r"\bban\s+raha\b"]
_SAYS_CANCELLED = [r"\bcancel(?:ed|led)\b", r"\bcancel\s+ho\s+(?:gaya|chuka)\b"]
_SAYS_ARRIVING = [r"\bpohanch\s+(?:raha|rahi|jayega|jaega|jaye\s*ga)\b", r"\barriv(?:e|es|ing)\b"]

STATUS_FORBIDDEN_CLAIMS = {
    "PREPARING_AT_HUB": _SAYS_DELIVERED + _SAYS_CANCELLED + _SAYS_EN_ROUTE,
    "EN_ROUTE_WITH_RIDER": _SAYS_DELIVERED + _SAYS_CANCELLED,
    "HELD_FOR_COD_CONFIRMATION": _SAYS_DELIVERED + _SAYS_CANCELLED + _SAYS_EN_ROUTE,
    "DELIVERED": _SAYS_PREPARING + _SAYS_CANCELLED + _SAYS_EN_ROUTE + _SAYS_ARRIVING,
    "NOT_FOUND": [r"\bmin(?:s|utes?)?\b"] + _SAYS_DELIVERED + _SAYS_EN_ROUTE + _SAYS_PREPARING + _SAYS_ARRIVING,
}

# How each status reads to a customer (Roman Urdu).
STATUS_PLAIN = {
    "PREPARING_AT_HUB": "order hub par tayyar ho raha hai",
    "EN_ROUTE_WITH_RIDER": "rider order le kar aap ki taraf aa raha hai",
    "HELD_FOR_COD_CONFIRMATION": "order aap ki COD confirmation ka intezar kar raha hai",
    "DELIVERED": "order deliver ho chuka hai",
    "NOT_FOUND": "yeh order system mein nahi mila",
}

# Internal fields a customer never needs to see; the LLM is not shown them.
_INTERNAL_KEYS = {
    "status_code", "hub_id", "rider_id", "pin_lat", "pin_lon", "old_confidence", "new_confidence",
    "eta_p50_mins", "eta_p90_mins", "priority", "confirmation_mode", "category", "recorded_details",
    "error", "reason", "normalized_address", "address_confidence", "cod_risk_prob", "dropoff_lat", "dropoff_lon",
    "road_distance_km", "scheduled_slot", "cod_confirmed",
}
# System codes and jargon that must not reach a customer: SNAKE_CASE codes, hub/rider IDs, model terms.
# Contact channels the business doesn't run: the LLM must not invent a next step that sends the customer to one.
_REFERRAL = re.compile(
    r"\b(?:help\s?line|call\s?cent(?:er|re)|customer\s+(?:care|service)|hotline|whats\s?app|e-?mail|website|"
    r"www\.|https?://|uan|toll[\s-]?free|rabta\s+number|contact\s+(?:us|karein|kar\s+sakt\w*))\b",
    flags=re.I,
)
_JARGON = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b|\bRDR\d+\b|\bP[59]0\b|(?i:\bconfidence\b|\bcalibrated\b|\ben[\s-]route\b)")

AGENT_TOOLS = (
    "get_order_status_and_eta",
    "reschedule_delivery",
    "clarify_delivery_address",
    "confirm_cod_order",
    "raise_customer_complaint",
)

# Structured output schema for Gemini tool selection.
ROUTER_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "tool": {"type": "STRING", "enum": [*AGENT_TOOLS, "none"]},
        "requested_slot": {"type": "STRING", "nullable": True},
        "address_text": {"type": "STRING", "nullable": True},
        "complaint_category": {
            "type": "STRING",
            "nullable": True,
            "enum": ["Food_Quality", "Rider_Conduct", "Late_Delivery", "Missing_Or_Damaged_Item", "Other"],
        },
        "cod_mode": {"type": "STRING", "nullable": True, "enum": ["OTP_CASH_CONFIRMED", "JAZZCASH_PREPAY_DISCOUNT"]},
    },
    "required": ["tool"],
}

ROUTER_PROMPT = (
    "You route RaftarExpress customer messages (Roman Urdu, Urdu-English mix or English) to exactly one tool.\n"
    "Tools:\n"
    "- get_order_status_and_eta: where is my order, how long, status questions.\n"
    "- reschedule_delivery: deliver later / at another time. Put the customer's wanted time in requested_slot.\n"
    "- clarify_delivery_address: customer gives or corrects an address or landmark. Copy only the address into address_text.\n"
    "- confirm_cod_order: customer confirms a cash-on-delivery order or asks to prepay (JazzCash/card). "
    "cod_mode is JAZZCASH_PREPAY_DISCOUNT only if they say they want to pay in advance by JazzCash or card; "
    "asking for a discount is not a request to prepay. Otherwise OTP_CASH_CONFIRMED.\n"
    "- raise_customer_complaint: cold or bad food, damaged or missing items, rude rider, very late delivery.\n"
    "- none: nothing above fits."
)


@dataclass
class AgentTurnResult:
    """Verified, tool-grounded customer agent response."""

    user_message: str
    order_id: int | None
    tool_called: str
    tool_output: dict[str, Any]
    reply_urdulish: str
    used_llm: bool
    hallucination_check_passed: bool
    router: str = "keywords"  # "llm" when Gemini chose the tool
    llm_candidate: str | None = None  # the LLM's draft reply, kept even when rejected
    llm_verdict: str = "not_run"  # accepted | rejected: <reason> | error: <type> | not_run


_SLOT_DAY = re.compile(r"\b(aaj|kal|parson|today|tomorrow)\b", re.I)
_SLOT_PART = re.compile(r"\b(subah|dopahar|sham|shaam|raat|morning|evening|night)\b", re.I)
_SLOT_HOUR = re.compile(r"\b(\d{1,2}(?::\d{2})?)\s*(baje|pm|am)\b", re.I)


def normalise_slot(text: str) -> str:
    """Pull a clean delivery time ("kal shaam 6 baje") out of a customer message; '' if none."""
    if _SLOT_HOUR.search(text) is None and _SLOT_DAY.search(text) is None and _SLOT_PART.search(text) is None:
        return ""
    parts = []
    for rx in (_SLOT_DAY, _SLOT_PART):
        m = rx.search(text)
        if m:
            parts.append(m.group(1).lower().replace("sham", "shaam").replace("shaaam", "shaam"))
    h = _SLOT_HOUR.search(text)
    if h:
        unit = h.group(2).lower()
        parts.append(f"{h.group(1)} {unit}" if unit == "baje" else f"{h.group(1)} {unit.upper()}")
    return " ".join(parts)


class UrduLishDeliveryAgent:
    """
    Customer-facing UrduLish (Roman Urdu + English) support agent with 5 deterministic tools:
      1. `get_order_status_and_eta`
      2. `reschedule_delivery`
      3. `clarify_delivery_address`
      4. `confirm_cod_order`
      5. `raise_customer_complaint`

    Enforces a strict two-layer Zero-Hallucination Architecture:
      - Layer 1: Tool-only state lookup (if `order_id` is missing or unknown in PostGIS/state store,
        returns `NOT_FOUND` immediately without invoking creative generation).
      - Layer 2: `verify_grounded_reply` checks that every numeric minute/PKR figure and delivery
        status phrase in any LLM-phrased response appears verbatim in `tool_output`; if ANY ungrounded
        number or status appears, it falls back deterministically to the verified template!
    """

    def __init__(self, enable_llm: bool = True) -> None:
        self._geocoder: HybridLahoreGeocoder | None = None
        self.api_key = settings.gemini_api_key.strip()
        self.enable_llm = enable_llm and bool(self.api_key) and self.api_key != "your_gemini_api_key_here"
        self._client = (
            genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=18_000, retry_options=types.HttpRetryOptions(attempts=3)),
            )
            if self.enable_llm
            else None
        )
        self._live_orders: dict[int, dict[str, Any]] = self._seed_live_orders_from_postgis()

    @property
    def geocoder(self) -> HybridLahoreGeocoder:
        if self._geocoder is None:
            self._geocoder = HybridLahoreGeocoder(enable_nominatim=False)
        return self._geocoder

    def _seed_live_orders_from_postgis(self) -> dict[int, dict[str, Any]]:
        """Load real recent orders from PostGIS and assign active operational lifecycle states."""
        engine = get_sqlalchemy_engine()
        with engine.connect() as conn:
            df = pd.read_sql(
                text(
                    """
                    SELECT
                        o.order_id,
                        o.hub_id,
                        o.rider_id,
                        o.area_name,
                        o.road_distance_km,
                        o.prep_wait_mins,
                        o.promised_eta_mins,
                        o.actual_delivery_mins,
                        o.payment_method,
                        o.order_value_pkr,
                        o.address_confidence,
                        o.weather_condition
                    FROM orders o
                    WHERE o.order_date = '2026-04-14'
                    ORDER BY o.order_id
                    LIMIT 25
                    """
                ),
                conn,
            )

        store: dict[int, dict[str, Any]] = {}
        stages = [
            "EN_ROUTE_WITH_RIDER",
            "PREPARING_AT_HUB",
            "HELD_FOR_COD_CONFIRMATION",
            "EN_ROUTE_WITH_RIDER",
            "DELIVERED",
        ]
        for idx, r in enumerate(df.itertuples(index=False)):
            oid = int(r.order_id)
            st = stages[idx % len(stages)]
            if str(r.payment_method) != "COD" and st == "HELD_FOR_COD_CONFIRMATION":
                st = "PREPARING_AT_HUB"

            is_rain = str(r.weather_condition) == "Rain"
            rem_p50 = round(max(6.0, float(r.actual_delivery_mins) * (0.48 if st == "EN_ROUTE_WITH_RIDER" else 0.85)), 1)
            rem_p90 = round(rem_p50 + (6.5 if is_rain else 4.5), 1)
            banner = "Delivered" if st == "DELIVERED" else format_customer_eta_range(rem_p50, rem_p90, is_rain=is_rain)

            store[oid] = {
                "order_id": oid,
                "status_code": st,
                "hub_id": str(r.hub_id),
                "rider_id": str(r.rider_id),
                "area_name": str(r.area_name),
                "road_distance_km": round(float(r.road_distance_km), 2),
                "eta_p50_mins": 0.0 if st == "DELIVERED" else rem_p50,
                "eta_p90_mins": 0.0 if st == "DELIVERED" else rem_p90,
                "eta_range_banner": banner,
                "payment_method": str(r.payment_method),
                "order_value_pkr": int(r.order_value_pkr),
                "address_confidence": round(float(r.address_confidence), 2),
                "scheduled_slot": "Immediate Standard",
                "cod_confirmed": st != "HELD_FOR_COD_CONFIRMATION",
            }
        return store

    @property
    def sample_order_ids(self) -> list[int]:
        return list(self._live_orders.keys())[:6]

    def _lookup_order(self, order_id: int | None) -> dict[str, Any] | None:
        if order_id is None:
            return None
        if order_id in self._live_orders:
            return self._live_orders[order_id]

        # Fallback read directly from PostGIS `orders` table for any valid historical ID in the 1.48M log!
        engine = get_sqlalchemy_engine()
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT order_id, hub_id, rider_id, area_name, road_distance_km,
                           actual_delivery_mins, payment_method, order_value_pkr,
                           address_confidence, weather_condition
                    FROM orders
                    WHERE order_id = :oid
                    LIMIT 1
                    """
                ),
                {"oid": int(order_id)},
            ).mappings().first()

        if not row:
            return None

        is_rain = str(row["weather_condition"]) == "Rain"
        p50 = round(max(7.0, float(row["actual_delivery_mins"]) * 0.55), 1)
        p90 = round(p50 + (6.0 if is_rain else 4.5), 1)
        rec = {
            "order_id": int(row["order_id"]),
            "status_code": "EN_ROUTE_WITH_RIDER",
            "hub_id": str(row["hub_id"]),
            "rider_id": str(row["rider_id"]),
            "area_name": str(row["area_name"]),
            "road_distance_km": round(float(row["road_distance_km"]), 2),
            "eta_p50_mins": p50,
            "eta_p90_mins": p90,
            "eta_range_banner": format_customer_eta_range(p50, p90, is_rain=is_rain),
            "payment_method": str(row["payment_method"]),
            "order_value_pkr": int(row["order_value_pkr"]),
            "address_confidence": round(float(row["address_confidence"]), 2),
            "scheduled_slot": "Immediate Standard",
            "cod_confirmed": True,
        }
        self._live_orders[int(order_id)] = rec
        return rec

    # =========================================================================
    # 5 DETERMINISTIC GROUNDED TOOLS
    # =========================================================================
    def get_order_status_and_eta(self, order_id: int) -> dict[str, Any]:
        """Tool 1: Fetch verified order lifecycle status and calibrated P50-P90 ETA range."""
        rec = self._lookup_order(order_id)
        if rec is None:
            return {
                "found": False,
                "order_id": order_id,
                "status_code": "NOT_FOUND",
                "error": f"Order #{order_id} system mein maujood nahi hai.",
            }
        return {"found": True, **rec}

    def reschedule_delivery(self, order_id: int, requested_slot: str) -> dict[str, Any]:
        """Tool 2: Reschedule an undelivered order to a customer-requested time window."""
        rec = self._lookup_order(order_id)
        if rec is None:
            return {"found": False, "order_id": order_id, "status_code": "NOT_FOUND"}
        if rec["status_code"] == "DELIVERED":
            return {
                "found": True,
                "order_id": order_id,
                "status_code": "DELIVERED",
                "reschedule_allowed": False,
                "reason": "Order pehle hi deliver ho chuka hai, is liye reschedule mumkin nahi.",
            }
        raw_slot = requested_slot.strip()
        # A short slot (the LLM router's) is kept as given; a long one is a whole sentence, so pull the time out.
        clean_slot = (raw_slot if len(raw_slot) <= 25 else normalise_slot(raw_slot) or raw_slot) or "Today 19:00-20:00"
        rec["scheduled_slot"] = clean_slot
        rec["eta_range_banner"] = f"Scheduled ({clean_slot})"
        return {
            "found": True,
            "order_id": order_id,
            "status_code": rec["status_code"],
            "reschedule_allowed": True,
            "new_slot": clean_slot,
            "hub_id": rec["hub_id"],
        }

    def clarify_delivery_address(self, order_id: int, raw_address_text: str) -> dict[str, Any]:
        """Tool 3: Normalize & geocode updated Roman-Urdu customer address and refresh confidence."""
        rec = self._lookup_order(order_id)
        if rec is None:
            return {"found": False, "order_id": order_id, "status_code": "NOT_FOUND"}

        norm = normalize_address(raw_address_text)
        parsed = heuristic_parse_address(norm)
        if not parsed.area:
            parsed.area = rec["area_name"]
        geo = self.geocoder.geocode(parsed)

        old_conf = rec["address_confidence"]
        rec["address_confidence"] = round(float(geo.confidence), 3)
        # Better pin confidence trims doorstep search buffer on P90 ETA!
        if geo.confidence >= 0.70 and rec["status_code"] != "DELIVERED":
            rec["eta_p90_mins"] = round(max(rec["eta_p50_mins"] + 3.0, rec["eta_p90_mins"] - 2.0), 1)
            rec["eta_range_banner"] = format_customer_eta_range(rec["eta_p50_mins"], rec["eta_p90_mins"])

        return {
            "found": True,
            "order_id": order_id,
            "status_code": rec["status_code"],
            "normalized_address": norm,
            "matched_landmark": geo.landmark_match_name or parsed.landmark or rec["area_name"],
            "pin_lat": round(float(geo.lat), 6),
            "pin_lon": round(float(geo.lon), 6),
            "old_confidence": old_conf,
            "new_confidence": rec["address_confidence"],
            "eta_range_banner": rec["eta_range_banner"],
        }

    def confirm_cod_order(self, order_id: int, mode: str = "OTP_CASH_CONFIRMED") -> dict[str, Any]:
        """Tool 4: Confirm high-risk Cash-on-Delivery order or switch to discounted JazzCash prepay."""
        rec = self._lookup_order(order_id)
        if rec is None:
            return {"found": False, "order_id": order_id, "status_code": "NOT_FOUND"}

        discount_pkr = 100 if "PREPAY" in mode.upper() or "JAZZCASH" in mode.upper() else 0
        final_amount = max(0, int(rec["order_value_pkr"]) - discount_pkr)
        rec["cod_confirmed"] = True
        if discount_pkr > 0:
            rec["payment_method"] = "JazzCash_Prepaid"
            rec["order_value_pkr"] = final_amount
        if rec["status_code"] == "HELD_FOR_COD_CONFIRMATION":
            rec["status_code"] = "PREPARING_AT_HUB"

        return {
            "found": True,
            "order_id": order_id,
            "status_code": rec["status_code"],
            "confirmation_mode": mode,
            "discount_applied_pkr": discount_pkr,
            "payable_amount_pkr": final_amount,
            "eta_range_banner": rec["eta_range_banner"],
        }

    def raise_customer_complaint(self, order_id: int, category: str, details: str) -> dict[str, Any]:
        """Tool 5: Register structured customer complaint ticket with SLA callback timer."""
        rec = self._lookup_order(order_id)
        if rec is None:
            return {"found": False, "order_id": order_id, "status_code": "NOT_FOUND"}

        priority = "HIGH_PRIORITY" if int(rec["order_value_pkr"]) >= 3000 else "STANDARD"
        sla_callback_mins = 10 if priority == "HIGH_PRIORITY" else 20
        ticket_id = f"CMP-{order_id % 100000:05d}"

        return {
            "found": True,
            "order_id": order_id,
            "status_code": rec["status_code"],
            "ticket_id": ticket_id,
            "category": category,
            "priority": priority,
            "sla_callback_mins": sla_callback_mins,
            "order_value_pkr": rec["order_value_pkr"],
            "recorded_details": details[:160],
        }

    # =========================================================================
    # ANTI-HALLUCINATION VERIFIER & TEMPLATE RENDERER
    # =========================================================================
    @staticmethod
    def verify_grounded_reply(reply_text: str, tool_output: dict[str, Any]) -> bool:
        """
        Verify that `reply_text` contains ZERO invented numbers (ETAs, PKR amounts, IDs)
        and ZERO contradicted order status claims relative to `tool_output`.
        """
        return UrduLishDeliveryAgent.grounding_problem(reply_text, tool_output) is None

    @staticmethod
    def grounding_problem(reply_text: str, tool_output: dict[str, Any]) -> str | None:
        """Why `reply_text` is not grounded in `tool_output`, or None if it is."""
        st = str(tool_output.get("status_code", "NOT_FOUND"))
        for bad_pat in STATUS_FORBIDDEN_CLAIMS.get(st, []):
            for hit in re.finditer(bad_pat, reply_text, flags=re.I):
                # "abhi delivered nahi hua" / "not delivered yet" deny the status rather than claim it.
                after = reply_text[hit.end(): hit.end() + 12]
                before = reply_text[max(0, hit.start() - 16): hit.start()]
                if re.search(r"\b(?:nahi|nahin|nai)\b", after, flags=re.I) or re.search(
                    r"\b(?:not|nahi|nahin|never)\b(?:\s+\w+)?\s*$|n't\s+(?:been\s+)?$", before, flags=re.I
                ):
                    continue
                return f"claims '{hit.group(0)}' but status is {st}"

        # Collect every number legally grounded in `tool_output`
        allowed_numbers: set[str] = set()
        raw_json = json.dumps(tool_output, ensure_ascii=False)  # keep "9–16" readable; ASCII escapes would read as "201316"
        for m in re.findall(r"\d+(?:\.\d+)?", raw_json):
            allowed_numbers.add(m)
            allowed_numbers.add(str(int(round(float(m)))))
            allowed_numbers.add(f"{int(round(float(m))):,}")

        # Inspect numbers appearing in the candidate reply (strip commas first)
        cleaned_reply = re.sub(r"(\d),(\d{3})", r"\1\2", reply_text)
        for tok in re.findall(r"\d+(?:\.\d+)?", cleaned_reply):
            if tok not in allowed_numbers:
                return f"number {tok} is not in the tool output"
        return None

    @staticmethod
    def _deterministic_urdulish_template(tool_name: str, out: dict[str, Any], order_id: int | None) -> str:
        if order_id is None:
            return (
                "Assalam-o-Alaikum! Baraye meharbani apna Order ID share karein "
                "(maslan #1200450) taake main system se exact status aur ETA check kar sakoon."
            )
        if not out.get("found", False):
            return (
                f"Maazrat! Order #{order_id} hamare live system mein nahi mila. "
                "Main andazay se koi ETA ya status nahi bata sakta — please apna Order ID dobara check karein."
            )

        status = STATUS_PLAIN.get(str(out.get("status_code")), "")
        banner = str(out.get("eta_range_banner", ""))
        if banner.startswith("Scheduled (") and banner.endswith(")"):
            eta_txt = f"Delivery '{banner[len('Scheduled ('):-1]}' par hogi."
        else:
            eta_txt = f"Andazan {banner} mein pohanch jaye ga."

        if tool_name == "get_order_status_and_eta":
            st = out["status_code"]
            if st == "DELIVERED":
                return f"Aap ka order #{order_id} ({out['area_name']}) deliver ho chuka hai. RaftarExpress ka shukriya!"
            if st == "HELD_FOR_COD_CONFIRMATION":
                return (
                    f"Aap ka order #{order_id} (PKR {out['order_value_pkr']}, cash on delivery) aap ki confirmation ka "
                    f"intezar kar raha hai. Confirm hote hi bhej diya jaye ga."
                )
            return f"Aap ka order #{order_id}: {status}. {eta_txt}"

        if tool_name == "reschedule_delivery":
            if not out.get("reschedule_allowed", False):
                return f"Order #{order_id} pehle hi deliver ho chuka hai, is liye waqt badla nahi ja sakta."
            return f"Jee zaroor! Order #{order_id} ab '{out['new_slot']}' par deliver hoga."

        if tool_name == "clarify_delivery_address":
            if out.get("status_code") == "DELIVERED":
                return f"Order #{order_id} pehle hi deliver ho chuka hai, is liye address ab badla nahi ja sakta."
            if float(out.get("new_confidence", 0)) >= 0.70:
                return (
                    f"Shukriya! Order #{order_id} ka address update ho gaya hai ({out['matched_landmark']} ke paas). "
                    f"{eta_txt}"
                )
            return (
                f"Shukriya, order #{order_id} ka address note kar liya hai. Location poori tarah match nahi hui, "
                "is liye qareeb ka koi mashhoor landmark bhi bata dein."
            )

        if tool_name == "confirm_cod_order":
            disc_txt = (
                f"PKR {out['discount_applied_pkr']} discount ke baad aap ko PKR {out['payable_amount_pkr']} dene hon ge."
                if out["discount_applied_pkr"] > 0
                else f"Delivery par PKR {out['payable_amount_pkr']} cash dena hoga."
            )
            if out.get("status_code") == "DELIVERED":
                return f"Order #{order_id} pehle hi deliver ho chuka hai, is liye ab confirmation ki zaroorat nahi."
            return f"Bohat shukriya! Order #{order_id} confirm ho gaya hai. {disc_txt} {eta_txt}"

        if tool_name == "raise_customer_complaint":
            return (
                f"Aap ki takleef ke liye maazrat! Order #{order_id} ki shikayat darj ho gayi hai (ticket {out['ticket_id']}). "
                f"Hamari team {out['sla_callback_mins']} minute mein aap se rabta kare gi."
            )

        return f"Order #{order_id}: {status}."

    def handle_message(self, user_message: str, explicit_order_id: int | None = None) -> AgentTurnResult:
        """Route a customer UrduLish message to the right verified tool, format, verify, and audit-log."""
        msg_low = user_message.lower()
        oid = explicit_order_id
        if oid is None:
            m_id = re.search(r"#?\b(\d{5,9})\b", user_message)
            if m_id:
                oid = int(m_id.group(1))

        if oid is None:
            out = {"found": False, "status_code": "NOT_FOUND", "reason": "MISSING_ORDER_ID"}
            reply = self._deterministic_urdulish_template("missing_id", out, None)
            self._log_audit(None, "missing_order_id_guard", user_message, out, reply, True)
            return AgentTurnResult(user_message, None, "missing_order_id_guard", out, reply, False, True)

        # 1. Choose the tool: Gemini (structured output) when available, keyword rules otherwise.
        router = "keywords"
        choice = self._route_with_llm(user_message) if self._client is not None else None
        if choice is not None and choice[0] in AGENT_TOOLS:
            router = "llm"
            tool_name, args = choice
        else:
            tool_name, args = self._route_with_keywords(user_message)
        tool_out = self._run_tool(tool_name, oid, args, user_message)

        # 2. Phrase the reply: the template is always ready; an LLM draft replaces it only if it passes the verifier.
        used_llm = False
        reply = self._deterministic_urdulish_template(tool_name, tool_out, oid)
        cand: str | None = None
        verdict = "not_run"
        if self._client is not None:
            try:
                view = self.customer_view(tool_out)
                cand = self._phrase_with_llm(user_message, tool_name, view)
                # Check against what the LLM was shown (plus the true status), so hidden fields can't leak.
                problem = self.grounding_problem(cand, {**view, "status_code": tool_out.get("status_code", "NOT_FOUND")}) \
                    if cand else "empty reply"
                if problem is None and re.search("[؀-ۿऀ-ॿ]", cand):
                    problem = "uses Urdu or Hindi script; customers here read Roman Urdu"
                if problem is None and (code := _JARGON.search(cand)):
                    problem = f"shows the customer a system term '{code.group(0)}'"
                if problem is None and (ref := _REFERRAL.search(cand)):
                    problem = f"sends the customer to a contact channel we don't have ('{ref.group(0)}')"
                if problem is None:
                    reply, used_llm, verdict = cand, True, "accepted"
                else:
                    verdict = f"rejected: {problem}"
            except Exception as exc:  # network, quota, safety block: the template answers instead
                verdict = f"error: {type(exc).__name__}"

        # 3. Final check on whatever is sent, template included.
        verified_ok = self.verify_grounded_reply(reply, tool_out)
        if not verified_ok and used_llm:
            reply, used_llm = self._deterministic_urdulish_template(tool_name, tool_out, oid), False
            verified_ok = self.verify_grounded_reply(reply, tool_out)

        self._log_audit(oid, tool_name, user_message, tool_out, reply, verified_ok)
        return AgentTurnResult(
            user_message=user_message,
            order_id=oid,
            tool_called=tool_name,
            tool_output=tool_out,
            reply_urdulish=reply,
            used_llm=used_llm,
            hallucination_check_passed=verified_ok,
            router=router,
            llm_candidate=cand,
            llm_verdict=verdict,
        )

    @staticmethod
    def customer_view(tool_out: dict[str, Any]) -> dict[str, Any]:
        """What the customer may be told: no internal IDs or codes, status as a plain phrase."""
        view = {k: v for k, v in tool_out.items() if k not in _INTERNAL_KEYS}
        view["status"] = STATUS_PLAIN.get(str(tool_out.get("status_code", "NOT_FOUND")), "")
        if "new_confidence" in tool_out:
            view["address_match"] = "strong" if float(tool_out["new_confidence"]) >= 0.70 else "weak, ask for a nearby landmark"
        if "priority" in tool_out:
            view["urgent_ticket"] = tool_out["priority"] == "HIGH_PRIORITY"
        return view

    # -------------------------------------------------------------------------
    def _route_with_llm(self, user_message: str) -> tuple[str, dict[str, Any]] | None:
        """Ask Gemini which tool fits and with what arguments. None if the call fails."""
        try:
            resp = self._client.models.generate_content(
                model=settings.gemini_model,
                contents=f"CUSTOMER_MSG: {user_message}",
                config=types.GenerateContentConfig(
                    system_instruction=ROUTER_PROMPT,
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=ROUTER_SCHEMA,
                ),
            )
            data = json.loads(resp.text or "{}")
        except Exception:
            return None
        tool = str(data.get("tool", "none"))
        args = {k: v for k, v in data.items() if k != "tool" and v not in (None, "")}
        return tool, args

    @staticmethod
    def _route_with_keywords(user_message: str) -> tuple[str, dict[str, Any]]:
        """Keyword rules across the 5 tools (the fallback router)."""
        msg_low = user_message.lower()
        if any(w in msg_low for w in ("complaint", "shikayat", "thanda", "rude", "damaged", "missing", "issue", "kharab")):
            return "raise_customer_complaint", {"complaint_category": "Food_Quality_Or_Rider_Conduct"}
        if any(w in msg_low for w in ("reschedule", "baad mein", "sham", "slot", "delay kar", "time change", "baje")):
            return "reschedule_delivery", {"requested_slot": normalise_slot(user_message) or "Today 19:00-20:00"}
        if any(w in msg_low for w in ("address", "gali", "samne", "house", "makan", "blk", "block", "pin", "landmark")):
            addr_part = user_message.split(":", 1)[1].strip() if ":" in user_message else user_message
            return "clarify_delivery_address", {"address_text": re.sub(r"#?\b\d{5,9}\b", "", addr_part).strip()}
        if any(w in msg_low for w in ("confirm", "cod", "jazzcash", "prepay", "haan", "yes paka")):
            mode = "JAZZCASH_PREPAY_DISCOUNT" if ("jazzcash" in msg_low or "prepay" in msg_low) else "OTP_CASH_CONFIRMED"
            return "confirm_cod_order", {"cod_mode": mode}
        return "get_order_status_and_eta", {}

    def _run_tool(self, tool_name: str, oid: int, args: dict[str, Any], user_message: str) -> dict[str, Any]:
        if tool_name == "raise_customer_complaint":
            return self.raise_customer_complaint(oid, str(args.get("complaint_category", "Other")), user_message)
        if tool_name == "reschedule_delivery":
            return self.reschedule_delivery(oid, str(args.get("requested_slot", "")))
        if tool_name == "clarify_delivery_address":
            addr = str(args.get("address_text") or re.sub(r"#?\b\d{5,9}\b", "", user_message)).strip()
            return self.clarify_delivery_address(oid, addr)
        if tool_name == "confirm_cod_order":
            return self.confirm_cod_order(oid, str(args.get("cod_mode", "OTP_CASH_CONFIRMED")))
        return self.get_order_status_and_eta(oid)

    def _phrase_with_llm(self, user_message: str, tool_name: str, tool_out: dict[str, Any]) -> str:
        sys_prompt = (
            "You are RaftarExpress's polite delivery support agent. Answer in Roman Urdu mixed with simple English, "
            "the way Lahore customers write. Use ONLY facts and numbers present in TOOL_JSON. Never invent a minute, "
            "ETA, price, phone number or status that is not in TOOL_JSON, even if the customer asks for one. "
            "If found is false, say the order could not be found and ask them to check the number. "
            "Describe only what TOOL_JSON shows was done; do not claim other actions (such as messaging the rider) "
            "or agree to refunds or discounts it does not show. Never send the customer somewhere else: no helpline, "
            "call centre, phone number, website, app screen, email or link, and no 'contact us' advice. "
            "Write in Latin letters only, no Urdu or Hindi script. "
            "Talk like a person, not a system: describe the order with the plain 'status' text, never field names, "
            "codes or words like 'en route', 'status code', 'hub ID' or 'confidence'. The only IDs you may mention "
            "are the order number and a complaint ticket number. If address_match is weak, ask for a nearby landmark. "
            "At most 2 short sentences."
        )
        resp = self._client.models.generate_content(
            model=settings.gemini_model,
            contents=f"CUSTOMER_MSG: {user_message}\nTOOL_NAME: {tool_name}\nTOOL_JSON: {json.dumps(tool_out, ensure_ascii=False)}",
            config=types.GenerateContentConfig(system_instruction=sys_prompt, temperature=0.0),
        )
        return (resp.text or "").strip()

    @staticmethod
    def _log_audit(
        order_id: int | None,
        tool_name: str,
        user_query: str,
        tool_out: dict[str, Any],
        reply: str,
        passed: bool,
    ) -> None:
        try:
            with get_psycopg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO agent_action_audit (
                            order_id, tool_name, user_query, tool_result_json, agent_reply, hallucination_check_passed
                        ) VALUES (%s, %s, %s, %s::jsonb, %s, %s);
                        """,
                        (order_id, tool_name, user_query, json.dumps(tool_out), reply, passed),
                    )
                conn.commit()
        except Exception:
            pass
