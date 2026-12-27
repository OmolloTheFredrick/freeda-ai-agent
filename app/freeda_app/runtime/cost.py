"""Per-turn cost cap: estimate a turn's spend and gate it on the budget.

There is no live price feed, so prices are **configuration**: a ``budget.prices``
table of USD per 1k tokens keyed by ``"provider/model"`` (or ``"provider"``
alone), plus a per-turn budget (``budget.usd``, or the ``FREEDA_TURN_BUDGET``
environment override). With no budget, or no price for any candidate on the
chosen tier's chain, every turn is allowed — so the default is exactly today's
behaviour and the cap only ever acts once you configure it.

When a turn's estimate exceeds the budget the cap asks through
``approvals.BROKER``; a denial cancels the turn, an approval spends it. The
question is asked with a blocking call, so callers run it off the event loop.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Optional

from freeda_app.runtime import context as ctx

#: Output tokens to assume when a turn sets no ``max_tokens``.
DEFAULT_OUT_TOKENS = 1000


def budget_usd() -> float:
    """The active per-turn budget in USD (0 = no cap).

    ``FREEDA_TURN_BUDGET`` wins over the config so a one-off run can be capped
    without editing ``freeda_tools.json``.
    """
    raw = os.environ.get("FREEDA_TURN_BUDGET")
    if raw not in (None, ""):
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            pass
    try:
        return max(0.0, float(ctx.BUDGET.get("usd") or 0.0))
    except (TypeError, ValueError):
        return 0.0


def price_for(provider: str, model: str) -> tuple[float, float]:
    """USD per 1k tokens ``(input, output)`` for a provider/model.

    Tries ``"provider/model"`` first, then a bare ``"model"``, then the
    ``"provider"`` default. ``(0.0, 0.0)`` means "no price" — free for the
    estimate, so an unpriced candidate never trips the cap by itself.
    """
    prices = ctx.BUDGET.get("prices") or {}
    if not isinstance(prices, dict):
        return 0.0, 0.0
    for key in (f"{provider}/{model}", str(model), str(provider)):
        entry = prices.get(key)
        if isinstance(entry, dict):
            try:
                return (max(0.0, float(entry.get("in") or 0.0)),
                        max(0.0, float(entry.get("out") or 0.0)))
            except (TypeError, ValueError):
                continue
    return 0.0, 0.0


def estimate_tokens(messages: list[dict[str, Any]],
                    max_tokens: Optional[int]) -> tuple[int, int]:
    """Rough ``(prompt, output)`` tokens for a turn.

    Prompt tokens come from the message text via ``context_utils`` (tiktoken
    when available); the output side is the turn's ``max_tokens``, or a small
    default. It is deliberately an estimate — the cap is a guardrail, not a bill.
    """
    from freeda_app.runtime import context_utils

    prompt = 0
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, str):
            prompt += context_utils.estimate_tokens(content)
    if isinstance(max_tokens, int) and max_tokens > 0:
        out = max_tokens
    else:
        out = DEFAULT_OUT_TOKENS
    return prompt, out


def estimate_usd(provider: str, model: str,
                 messages: list[dict[str, Any]],
                 max_tokens: Optional[int]) -> float:
    """Estimated USD for one turn on ``provider/model`` (0 when unpriced)."""
    pin, pout = price_for(provider, model)
    if pin <= 0.0 and pout <= 0.0:
        return 0.0
    prompt, out = estimate_tokens(messages, max_tokens)
    return round((prompt / 1000.0) * pin + (out / 1000.0) * pout, 6)


def cheapest_candidate(brain: str) -> Optional[tuple[str, str]]:
    """The priced chain candidate with the lowest blended price, if any.

    The prompt/output size is the same for every candidate, so "cheapest" is
    just the lowest ``in + out`` price. Returns ``None`` when no candidate on
    the chain has a price — the cap then stays out of the way.
    """
    try:
        from freeda_app.runtime import brains

        candidates = brains.chain(brain)
    except Exception:  # noqa: BLE001 - a missing chain is not a cost problem
        return None
    best: Optional[tuple[float, str, str]] = None
    for cand in candidates:
        pin, pout = price_for(cand.provider, cand.model)
        if pin <= 0.0 and pout <= 0.0:
            continue
        score = pin + pout
        if best is None or score < best[0]:
            best = (score, cand.provider, cand.model)
    if best is None:
        return None
    return best[1], best[2]


def check_turn(brain: str, messages: list[dict[str, Any]],
               max_tokens: Optional[int]) -> dict[str, Any]:
    """Whether a turn fits the budget, without asking anyone.

    ``needs_approval`` is True only when a budget and a price are both set and
    the estimate exceeds the budget. Everything else returns ``allowed`` True,
    so an un-configured cap is inert.
    """
    budget = budget_usd()
    if budget <= 0.0:
        return {"allowed": True, "asked": False, "budget": budget, "usd": 0.0}
    pick = cheapest_candidate(brain)
    if pick is None:
        return {"allowed": True, "asked": False, "budget": budget, "usd": 0.0}
    provider, model = pick
    usd = estimate_usd(provider, model, messages, max_tokens)
    info: dict[str, Any] = {"allowed": usd <= budget, "asked": False,
                            "budget": budget, "usd": usd,
                            "provider": provider, "model": model}
    if usd > budget:
        info["allowed"] = False
        info["needs_approval"] = True
    return info


def gate(brain: str, messages: list[dict[str, Any]],
         max_tokens: Optional[int],
         ask: Optional[Callable[..., Any]] = None) -> dict[str, Any]:
    """Check a turn and, when it is over budget, ask to spend it anyway.

    ``ask`` defaults to :func:`approvals.request_approval`; a caller may inject
    one (tests do). A denial sets ``allowed`` False and a ``message`` the client
    can surface; an approval clears ``needs_approval`` so the turn proceeds.
    """
    info = check_turn(brain, messages, max_tokens)
    if not info.get("needs_approval"):
        return info
    if ask is None:
        from freeda_app.runtime import approvals

        ask = approvals.request_approval
    approved = bool(ask(
        title="This turn is over budget",
        message=(f"Estimated ${info['usd']:.4f} on {info['provider']}/"
                 f"{info['model']} exceeds the ${info['budget']:.4f} "
                 f"per-turn budget for the {brain} tier."),
        question="Spend it anyway?",
        approve_label="Spend anyway",
        deny_label="Cancel turn",
        kind="budget",
    ))
    info["asked"] = True
    info["allowed"] = approved
    info.pop("needs_approval", None)
    if not approved:
        info["message"] = (f"turn cancelled: estimated ${info['usd']:.4f} over "
                           f"the ${info['budget']:.4f} budget")
    return info
