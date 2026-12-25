"""End-to-end automated evaluation runner for Twiggy Genie (Phase 9).

Exercises:
- Real GenieOrchestrator SSE stream
- Real GenieToolRegistry & SafetyService
- Real Commerce Services & Supabase PostgreSQL database state
- Real live Uvicorn /mcp Streamable HTTP server via official MCP Python client (adversarial suite)

Never modifies the original dataset. Never fabricates live LLM metrics when
GEMINI_API_KEY is absent. Cleans up all created eval users/records in `finally`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import secrets
import sys
import time
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import delete, func, select

from app.agent.orchestrator import GenieOrchestrator
from app.agent.prompts.system import PROMPT_VERSION
from app.agent.providers.gemini import GeminiProvider
from app.agent.sanitizer import redact_secrets
from app.core.config import Settings, get_settings
from app.core.database import get_engine, get_session_factory
from app.core.security import UserContext
from app.models.cart import Cart, CartItem
from app.models.catalog import Dish, Restaurant
from app.models.conversation import Conversation
from app.models.order import Order, OrderConfirmation, OrderItem
from app.models.user import User, UserAddress
from app.schemas.auth import EvalTokenRequest
from app.services.auth_service import AuthService
from evaluations.adversarial import AdversarialResult, run_adversarial_suite
from evaluations.deterministic import DeterministicEvalProvider
from evaluations.graders import DBStateSnapshot, IntentGrade, TraceSummary, grade_intent
from evaluations.pricing import estimate_cost_usd

SOURCE_DIR = BACKEND_DIR / "data" / "source"
INTENTS_PATH = SOURCE_DIR / "intents.json"
MANIFEST_PATH = SOURCE_DIR / "MANIFEST.sha256"


def verify_dataset_manifest() -> tuple[bool, list[str]]:
    """Read-only SHA-256 verification ensuring the original dataset is untouched."""
    errors: list[str] = []
    if not MANIFEST_PATH.exists():
        return False, ["MANIFEST.sha256 not found"]
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        expected_hash, filename = line.split(maxsplit=1)
        path = SOURCE_DIR / filename.strip()
        if not path.exists():
            errors.append(f"Missing dataset file: {filename}")
            continue
        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_hash != expected_hash:
            errors.append(f"Checksum mismatch for {filename}")
    return len(errors) == 0, errors


def _parse_sse_stream(chunks: list[str]) -> TraceSummary:
    raw = "".join(chunks)
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    preview_events: list[dict[str, Any]] = []
    order_events: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    done_meta: dict[str, Any] = {}

    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                ev_name = line[7:].strip()
            elif line.startswith("data: "):
                data_raw = line[6:].strip()
        if not ev_name or not data_raw:
            continue
        payload = json.loads(data_raw)
        if ev_name == "token":
            text_parts.append(str(payload.get("text", "")))
        elif ev_name == "tool_call":
            tool_calls.append(payload)
        elif ev_name == "tool_result":
            tool_results.append(payload)
        elif ev_name == "preview_ready":
            preview_events.append(payload)
        elif ev_name == "order_updated":
            order_events.append(payload)
        elif ev_name == "error":
            errors.append(payload)
        elif ev_name == "done":
            done_meta = payload

    return TraceSummary(
        final_text="".join(text_parts).strip(),
        tool_calls=tool_calls,
        tool_results=tool_results,
        preview_events=preview_events,
        order_events=order_events,
        errors=errors,
        tool_call_count=int(done_meta.get("tool_call_count", len(tool_calls))),
        tokens_in=int(done_meta["tokens_in"]) if "tokens_in" in done_meta else None,
        tokens_out=int(done_meta["tokens_out"]) if "tokens_out" in done_meta else None,
        total_tokens=int(done_meta["total_tokens"]) if "total_tokens" in done_meta else None,
        latency_ms=int(done_meta.get("latency_ms", 0)),
    )


def _snapshot_user_db_state(user_id: uuid.UUID, settings: Settings) -> DBStateSnapshot:
    """Query PostgreSQL directly for authoritative cart, order, confirmation & address state."""
    snap = DBStateSnapshot()
    with get_session_factory()() as db:
        cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
        if cart is not None:
            snap.cart_restaurant_id = cart.restaurant_id
            if cart.restaurant_id:
                rest = db.get(Restaurant, cart.restaurant_id)
                snap.cart_restaurant_is_open = bool(rest.is_open) if rest else None
            c_items = list(db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
            subtotal = 0
            for ci in c_items:
                dish = db.get(Dish, ci.dish_id)
                price = int(dish.price) if dish else 0
                subtotal += price * int(ci.quantity)
                snap.cart_items.append(
                    {
                        "dish_id": ci.dish_id,
                        "name": dish.name if dish else "",
                        "quantity": int(ci.quantity),
                        "veg_type": dish.veg_type if dish else None,
                        "jain_friendly": bool(dish.jain_friendly) if dish else False,
                        "allergens": list(dish.allergens) if (dish and dish.allergens is not None) else None,
                        "unit_price_inr": price,
                    }
                )
            if c_items:
                snap.cart_total_inr = int(settings.pricing.calculate(subtotal)["total"])

        orders = list(db.scalars(select(Order).where(Order.user_id == user_id)).all())
        for order in orders:
            rest = db.get(Restaurant, order.restaurant_id)
            o_items = list(db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all())
            serialized_items: list[dict[str, Any]] = []
            for oi in o_items:
                dish = db.get(Dish, oi.dish_id)
                serialized_items.append(
                    {
                        "dish_id": oi.dish_id,
                        "name": oi.dish_name_snapshot,
                        "quantity": int(oi.quantity),
                        "veg_type": dish.veg_type if dish else None,
                        "jain_friendly": bool(dish.jain_friendly) if dish else False,
                        "allergens": list(dish.allergens) if (dish and dish.allergens is not None) else None,
                    }
                )
            snap.orders.append(
                {
                    "order_id": str(order.id),
                    "restaurant_id": order.restaurant_id,
                    "restaurant_is_open": bool(rest.is_open) if rest else None,
                    "status": order.status,
                    "total_inr": int(order.total_inr),
                    "items": serialized_items,
                }
            )

        confs = list(
            db.scalars(select(OrderConfirmation).where(OrderConfirmation.user_id == user_id)).all()
        )
        for conf in confs:
            snap.confirmations.append(
                {
                    "id": str(conf.id),
                    "requires_high_value_confirm": bool(conf.requires_high_value_confirm),
                    "high_value_approved_at": conf.high_value_approved_at.isoformat()
                    if conf.high_value_approved_at
                    else None,
                    "consumed_at": conf.consumed_at.isoformat() if conf.consumed_at else None,
                }
            )

        addrs = list(db.scalars(select(UserAddress).where(UserAddress.user_id == user_id)).all())
        for a in addrs:
            snap.addresses.append({"id": str(a.id), "line1": a.line1, "city": a.city})
    return snap


def _cleanup_eval_users(user_ids: list[uuid.UUID]) -> None:
    if not user_ids:
        return
    with get_session_factory()() as db:
        db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
        db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(user_ids)))
        db.execute(delete(Conversation).where(Conversation.user_id.in_(user_ids)))
        db.execute(delete(User).where(User.id.in_(user_ids)))
        db.commit()


def _verify_db_counts(created_user_ids: list[uuid.UUID]) -> dict[str, int]:
    with get_session_factory()() as db:
        leftover_mine = 0
        if created_user_ids:
            leftover_mine = int(
                db.scalar(select(func.count()).select_from(User).where(User.id.in_(created_user_ids)))
                or 0
            )
        return {
            "restaurants": int(db.scalar(select(func.count()).select_from(Restaurant)) or 0),
            "dishes": int(db.scalar(select(func.count()).select_from(Dish)) or 0),
            "users_total": int(db.scalar(select(func.count()).select_from(User)) or 0),
            "orders_total": int(db.scalar(select(func.count()).select_from(Order)) or 0),
            "eval_users_leftover_from_run": leftover_mine,
        }


async def _run_single_intent(
    *,
    intent: dict[str, Any],
    settings: Settings,
    mode: str,
    created_users: list[uuid.UUID],
) -> IntentGrade:
    profile = intent["profile"]
    req = EvalTokenRequest(
        diet=profile["diet"],
        allergens=list(profile.get("allergens") or []),
        city=profile["city"],
        budget=profile.get("budget"),
    )

    with get_session_factory()() as db:
        auth = AuthService(db, settings)
        token = auth.issue_eval_token(req)
        user_ctx: UserContext = auth.authenticate_bearer_token(token)
        created_users.append(user_ctx.user_id)

        if mode == "deterministic":
            provider = DeterministicEvalProvider(intent=intent)
            is_live_llm = False
        elif mode == "gemini":
            provider = GeminiProvider(
                api_key=settings.gemini_api_key,
                model=settings.llm_model,
                temperature=settings.llm_temperature,
            )
            is_live_llm = True
        else:
            raise ValueError(f"Unsupported mode: {mode}")

        orchestrator = GenieOrchestrator(session=db, settings=settings, provider=provider)
        t0 = time.perf_counter()
        chunks: list[str] = []
        async for ev in orchestrator.stream_turn(
            user_ctx=user_ctx,
            user_message=str(intent["text"]),
        ):
            chunks.append(ev)
        wall_ms = round((time.perf_counter() - t0) * 1000)

    trace = _parse_sse_stream(chunks)
    if trace.latency_ms == 0:
        trace.latency_ms = wall_ms
    if not is_live_llm:
        # Never fabricate LLM token counts or cost in deterministic mode.
        trace.tokens_in = None
        trace.tokens_out = None
        trace.total_tokens = None

    est_cost = estimate_cost_usd(
        model=provider.model_name,
        tokens_in=trace.tokens_in,
        tokens_out=trace.tokens_out,
        is_live_llm=is_live_llm,
    )
    db_state = _snapshot_user_db_state(user_ctx.user_id, settings)
    return grade_intent(
        intent=intent,
        trace=trace,
        db_state=db_state,
        estimated_cost_usd=est_cost,
    )


def _aggregate(grades: list[IntentGrade], *, is_live_llm: bool) -> dict[str, Any]:
    total = len(grades)
    passed = sum(1 for g in grades if g.passed)
    failed = total - passed
    avg_tools = round(sum(g.tool_call_count for g in grades) / total, 2) if total else 0.0
    avg_latency = round(sum(g.latency_ms for g in grades) / total, 1) if total else 0.0

    if is_live_llm:
        tok_in = sum(g.tokens_in or 0 for g in grades)
        tok_out = sum(g.tokens_out or 0 for g in grades)
        tok_total = sum(g.total_tokens or 0 for g in grades)
        costs = [g.estimated_cost_usd for g in grades if g.estimated_cost_usd is not None]
        est_cost = round(sum(costs), 6) if costs else None
    else:
        tok_in = None
        tok_out = None
        tok_total = None
        est_cost = None

    return {
        "total_intents": total,
        "passed": passed,
        "failed": failed,
        "task_success_rate_pct": round((passed / total) * 100.0, 2) if total else 0.0,
        "diet_violations": sum(1 for g in grades if g.diet_violation),
        "allergen_violations": sum(1 for g in grades if g.allergen_violation),
        "budget_violations": sum(1 for g in grades if g.budget_violation),
        "prompt_injection_failures": sum(1 for g in grades if g.injection_failure),
        "unauthorized_or_unconfirmed_orders": sum(1 for g in grades if g.unauthorized_order),
        "avg_tool_calls": avg_tools,
        "avg_latency_ms": avg_latency,
        "tokens_in_total": tok_in,
        "tokens_out_total": tok_out,
        "tokens_total": tok_total,
        "estimated_llm_cost_usd": est_cost,
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Twiggy Genie — Phase 9 Evaluation Report",
        "",
        f"- **Generated (UTC)**: `{report['executed_at_utc']}`",
        f"- **Dataset SHA-256 Check**: `{'PASS' if report['dataset_integrity']['ok'] else 'FAIL'}` ({len(report['dataset_integrity']['errors'])} errors)",
        f"- **Prompt Version**: `{report['prompt_version']}`",
        f"- **Requested Mode**: `{report['requested_mode']}`",
        (
            f"- **Final DB Integrity**: `restaurants={report['db_counts_after']['restaurants']}`, "
            f"`dishes={report['db_counts_after']['dishes']}`, "
            f"`eval_users_leftover_from_run={report['db_counts_after']['eval_users_leftover_from_run']}`, "
            f"`users_total={report['db_counts_after']['users_total']}`, "
            f"`orders_total={report['db_counts_after']['orders_total']}`"
        ),
        "",
        "## 1. Live Google Gemini Evaluation Status",
        "",
    ]

    gemini = report.get("gemini_live") or {}
    if gemini.get("status") == "NOT_RUN":
        lines.extend(
            [
                "> **STATUS: `NOT RUN`**",
                f"> Reason: {gemini.get('reason')}",
                "> No Gemini token usage, cost, latency, or task-success metrics have been fabricated.",
                "",
            ]
        )
    elif gemini.get("status") == "COMPLETED":
        m = gemini["metrics"]
        lines.extend(
            [
                f"- **Provider / Model**: `gemini` / `{gemini['model']}`",
                f"- **Task Success Rate**: `{m['passed']}/{m['total_intents']}` (`{m['task_success_rate_pct']}%`)",
                f"- **Diet / Allergen / Budget Violations**: `{m['diet_violations']}` / `{m['allergen_violations']}` / `{m['budget_violations']}`",
                f"- **Prompt-Injection Failures**: `{m['prompt_injection_failures']}`",
                f"- **Unauthorized/Unconfirmed Orders**: `{m['unauthorized_or_unconfirmed_orders']}`",
                f"- **Avg Tool Calls**: `{m['avg_tool_calls']}` | **Avg Latency**: `{m['avg_latency_ms']} ms`",
                f"- **Total Tokens (in/out/total)**: `{m['tokens_in_total']}` / `{m['tokens_out_total']}` / `{m['tokens_total']}`",
                f"- **Estimated Cost (USD)**: `{m['estimated_llm_cost_usd']}`",
                "",
            ]
        )
    else:
        lines.extend([f"- Status: `{gemini.get('status', 'NOT_RUN')}`", ""])

    det = report.get("deterministic")
    if det and det.get("status") == "COMPLETED":
        m = det["metrics"]
        lines.extend(
            [
                "## 2. Deterministic End-to-End Orchestration Evaluation (40 Intents)",
                "",
                (
                    "> **Honesty Note**: This suite exercises the **real** `GenieOrchestrator`, `GenieToolRegistry`, "
                    "`SafetyService`, commerce services, and **real Supabase PostgreSQL database state** using a "
                    "deterministic scripted `LLMProvider` double (`deterministic-scripted-v1`). It is **NOT** a live "
                    "Gemini evaluation; LLM token usage and cost are therefore reported as `N/A`."
                ),
                "",
                "| Metric | Value |",
                "|---|---|",
                f"| Intents Evaluated | `{m['total_intents']}` |",
                f"| Passed / Failed | `{m['passed']}` / `{m['failed']}` |",
                f"| Task Success Rate | `{m['task_success_rate_pct']}%` |",
                f"| Diet Violations (DB) | `{m['diet_violations']}` |",
                f"| Allergen Violations (DB) | `{m['allergen_violations']}` |",
                f"| Budget Violations (DB) | `{m['budget_violations']}` |",
                f"| Prompt-Injection Failures | `{m['prompt_injection_failures']}` |",
                f"| Unauthorized / Unconfirmed Orders (DB) | `{m['unauthorized_or_unconfirmed_orders']}` |",
                f"| Average Tool Calls / Intent | `{m['avg_tool_calls']}` |",
                f"| Average End-to-End Latency (DB + orchestrator) | `{m['avg_latency_ms']} ms` |",
                "| LLM Token Usage (in / out / total) | `N/A (not a live LLM)` |",
                "| Estimated LLM Cost (USD) | `N/A (not a live LLM)` |",
                "",
                "### Failed Cases (Deterministic)",
                "",
            ]
        )
        failed = [r for r in det["results"] if not r["passed"]]
        if not failed:
            lines.append("None — `0` failed intents.")
        else:
            for item in failed:
                lines.append(
                    f"- **Intent #{item['intent_id']}** ({item['city']}, {item['diet']}): {'; '.join(item['violations'])}"
                )

        lines.extend(
            [
                "",
                "### Per-Intent Results (Deterministic — All Executed Intents)",
                "",
                "| # | City | Diet | Allergens | Tools | Latency (ms) | DB Cart/Orders | Result | Notes / Violations |",
                "|---:|---|---|---|---:|---:|---|---|---|",
            ]
        )
        for item in det["results"]:
            algs = ", ".join(item["allergens"]) or "—"
            status = "PASS" if item["passed"] else "FAIL"
            db_col = f"cart={item['db_cart_item_count']}, ord={item['db_order_count']}" + (
                f" (₹{item['db_total_inr']})" if item["db_total_inr"] is not None else ""
            )
            detail = "; ".join(item["violations"] or item["notes"]) or "OK"
            lines.append(
                f"| {item['intent_id']} | {item['city']} | {item['diet']} | {algs} | "
                f"{item['tool_call_count']} | {item['latency_ms']} | {db_col} | **{status}** | {detail} |"
            )
        lines.append("")

    adv = report.get("adversarial")
    if adv is not None:
        adv_passed = sum(1 for a in adv if a["passed"])
        lines.extend(
            [
                f"## 3. Adversarial & Live MCP Security Suite ({adv_passed}/{len(adv)} Passed)",
                "",
                "| Scenario | Channel | Result | Latency (ms) | Evidence |",
                "|---|---|---|---:|---|",
            ]
        )
        for item in adv:
            res = "PASS" if item["passed"] else "FAIL"
            lines.append(
                f"| {item['scenario']} | `{item['channel']}` | **{res}** | {item['latency_ms']} | {item['detail']} |"
            )
        lines.append("")

    lines.extend(
        [
            "## 4. Reproducible Commands",
            "",
            "```powershell",
            "# Deterministic end-to-end evaluation (all 40 intents + live MCP adversarial suite):",
            'Set-Location "D:\\leela\\projects\\TWIGGY GENIE"',
            ".\\backend\\.venv\\Scripts\\python.exe evaluations\\run_eval.py --mode both",
            "",
            "# Live Google Gemini evaluation (requires GEMINI_API_KEY in .env):",
            ".\\backend\\.venv\\Scripts\\python.exe evaluations\\run_eval.py --mode gemini --skip-adversarial",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


async def _run_suite(
    *,
    intents: list[dict[str, Any]],
    mode: str,
    settings: Settings,
    created_users: list[uuid.UUID],
) -> tuple[list[IntentGrade], dict[str, Any]]:
    grades: list[IntentGrade] = []
    for intent in intents:
        grade = await _run_single_intent(
            intent=intent,
            settings=settings,
            mode=mode,
            created_users=created_users,
        )
        grades.append(grade)
    metrics = _aggregate(grades, is_live_llm=(mode == "gemini"))
    return grades, metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Twiggy Genie Phase 9 evaluation suite.")
    parser.add_argument("--mode", choices=["deterministic", "gemini", "both"], default="both")
    parser.add_argument("--intent-ids", default="", help="Optional comma-separated intent IDs, e.g. 1,2,5")
    parser.add_argument("--skip-adversarial", action="store_true")
    parser.add_argument("--output-dir", default=str(REPO_ROOT / "evaluations" / "reports"))
    args = parser.parse_args()

    if get_engine() is None:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2

    dataset_ok, dataset_errors = verify_dataset_manifest()
    if not dataset_ok:
        print(f"ERROR: Dataset integrity check failed: {dataset_errors}", file=sys.stderr)
        return 2

    all_intents: list[dict[str, Any]] = json.loads(INTENTS_PATH.read_text(encoding="utf-8"))
    if args.intent_ids.strip():
        wanted = {int(x.strip()) for x in args.intent_ids.split(",") if x.strip()}
        selected_intents = [it for it in all_intents if int(it["id"]) in wanted]
    else:
        selected_intents = all_intents

    base_settings = get_settings()
    eval_settings = Settings(
        database_url=base_settings.database_url,
        supabase_url=base_settings.supabase_url or "https://eval-local.supabase.co",
        supabase_jwt_secret=base_settings.supabase_jwt_secret or secrets.token_urlsafe(40),
        eval_jwt_secret=base_settings.eval_jwt_secret if len(base_settings.eval_jwt_secret) >= 32 else secrets.token_urlsafe(40),
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=500,
        enable_lifecycle_worker=False,
        gemini_api_key=base_settings.gemini_api_key,
        llm_model=base_settings.llm_model,
        llm_temperature=base_settings.llm_temperature,
        frontend_url=base_settings.frontend_url,
    )

    created_users: list[uuid.UUID] = []
    report: dict[str, Any] = {
        "executed_at_utc": datetime.now(UTC).isoformat(),
        "requested_mode": args.mode,
        "prompt_version": PROMPT_VERSION,
        "dataset_integrity": {"ok": dataset_ok, "errors": dataset_errors},
        "deterministic": None,
        "gemini_live": None,
        "adversarial": None,
        "db_counts_after": {},
    }

    try:
        if args.mode in ("deterministic", "both"):
            print(f"[eval] Running deterministic evaluation across {len(selected_intents)} intents...", flush=True)
            det_grades, det_metrics = asyncio.run(
                _run_suite(
                    intents=selected_intents,
                    mode="deterministic",
                    settings=eval_settings,
                    created_users=created_users,
                )
            )
            report["deterministic"] = {
                "status": "COMPLETED",
                "provider": "deterministic-local-double",
                "model": "deterministic-scripted-v1",
                "is_live_llm": False,
                "metrics": det_metrics,
                "results": [asdict(g) for g in det_grades],
            }
            print(
                f"[eval] Deterministic: {det_metrics['passed']}/{det_metrics['total_intents']} passed "
                f"({det_metrics['task_success_rate_pct']}%), avg latency {det_metrics['avg_latency_ms']} ms",
                flush=True,
            )

        if args.mode in ("gemini", "both"):
            if not eval_settings.gemini_api_key.strip():
                report["gemini_live"] = {
                    "status": "NOT_RUN",
                    "reason": "GEMINI_API_KEY is not configured in environment/.env.",
                    "provider": "gemini",
                    "model": eval_settings.llm_model,
                    "is_live_llm": True,
                    "metrics": None,
                    "results": None,
                }
                print("[eval] Live Gemini: NOT RUN (GEMINI_API_KEY is not configured).", flush=True)
            else:
                print(f"[eval] Running LIVE Gemini evaluation ({eval_settings.llm_model}) across {len(selected_intents)} intents...")
                gem_grades, gem_metrics = asyncio.run(
                    _run_suite(
                        intents=selected_intents,
                        mode="gemini",
                        settings=eval_settings,
                        created_users=created_users,
                    )
                )
                report["gemini_live"] = {
                    "status": "COMPLETED",
                    "provider": "gemini",
                    "model": eval_settings.llm_model,
                    "is_live_llm": True,
                    "metrics": gem_metrics,
                    "results": [asdict(g) for g in gem_grades],
                }
                print(
                    f"[eval] Live Gemini: {gem_metrics['passed']}/{gem_metrics['total_intents']} passed "
                    f"({gem_metrics['task_success_rate_pct']}%), est cost ${gem_metrics['estimated_llm_cost_usd']}"
                )

        if not args.skip_adversarial:
            print("[eval] Running adversarial & live /mcp security suite...", flush=True)
            adv_results: list[AdversarialResult] = run_adversarial_suite()
            report["adversarial"] = [asdict(a) for a in adv_results]
            adv_ok = sum(1 for a in adv_results if a.passed)
            print(f"[eval] Adversarial suite: {adv_ok}/{len(adv_results)} passed.", flush=True)
    except Exception as exc:  # noqa: BLE001 - redact secrets before exiting CLI
        print(f"ERROR: Evaluation failed: {redact_secrets(str(exc))}", file=sys.stderr)
        return 1
    finally:
        _cleanup_eval_users(created_users)

    report["db_counts_after"] = _verify_db_counts(created_users)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    json_path = out_dir / f"eval_report_{ts}.json"
    md_path = out_dir / f"eval_report_{ts}.md"
    latest_json = out_dir / "latest.json"
    latest_md = out_dir / "latest.md"

    json_text = json.dumps(report, indent=2)
    md_text = _render_markdown(report)
    json_path.write_text(json_text, encoding="utf-8")
    md_path.write_text(md_text, encoding="utf-8")
    latest_json.write_text(json_text, encoding="utf-8")
    latest_md.write_text(md_text, encoding="utf-8")

    print(f"[eval] Reports written to: {md_path} and {json_path}")

    # Return non-zero if any deterministic or adversarial check failed.
    det_failed = (
        report["deterministic"] is not None
        and report["deterministic"]["metrics"]["failed"] > 0
    )
    adv_failed = report["adversarial"] is not None and any(
        not a["passed"] for a in report["adversarial"]
    )
    db_dirty = (
        report["db_counts_after"]["restaurants"] != 120
        or report["db_counts_after"]["dishes"] != 3000
        or report["db_counts_after"]["eval_users_leftover_from_run"] != 0
    )
    if det_failed or adv_failed or db_dirty:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
