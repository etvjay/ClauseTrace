"""Shared answer layer for both ClauseTrace arms.

Fairness contract (OBJECTIVE.md section 5): the graph arm and the vector
arm differ ONLY in which source spans they retrieve.  Everything from the
retrieved spans onward lives here and is shared verbatim: the same context
packing under the same token budget, the same prompt (``PROMPT_HASH`` is
recorded in every run manifest), the same answer model via
``gemini.generate_json``, and the same output validation.

The prompt is deliberately retrieval-agnostic: it never mentions how the
passages were found, so neither arm gets a prompt advantage.

Gold annotations never enter this module.  The model may cite only span
IDs that were actually supplied; anything else is a parse failure, and a
technical failure is raised, never silently rewritten as ``NotMentioned``.
"""
from __future__ import annotations

import hashlib

from . import config, gemini
from .data import SourceSpan

LABELS = ("Entailment", "Contradiction", "NotMentioned")

SYSTEM_TEMPLATE = """\
You are a contract-review analyst performing document-level natural \
language inference on a non-disclosure agreement (NDA).

You will be given one hypothesis about the agreement and a set of numbered \
passages taken from that single agreement. Each passage is labelled with a \
span ID in square brackets, for example [123:4].

Classify the hypothesis using ONLY the supplied passages:
- "Entailment": the passages establish that the hypothesis is true of \
this agreement.
- "Contradiction": the passages establish that the hypothesis is false of \
this agreement (for example, the agreement permits what the hypothesis \
says it prohibits, or states the opposite obligation).
- "NotMentioned": the supplied passages do not address the hypothesis, so \
neither Entailment nor Contradiction can be established from them.

Rules:
- Base the classification solely on the supplied passages. Do not use \
outside knowledge of other agreements and do not assume provisions that \
are not shown.
- Watch for definitions, exceptions, qualifications, conditions, and \
survival or termination language in the passages: they can change the \
scope of an obligation.
- "evidence_span_ids" must list every supplied span that supports the \
classification, copied exactly as shown, and no others. Cite all \
supporting spans, including spans that are redundant with each other. \
Never invent a span ID and never cite a span that was not supplied.
- If the label is "NotMentioned", "evidence_span_ids" must be an empty list.
- "rationale" is one or two sentences grounded in the cited passages.

Respond with a single JSON object and nothing else, in exactly this shape:
{"label": "Entailment | Contradiction | NotMentioned", \
"rationale": "short explanation", "evidence_span_ids": ["123:4"]}
"""

PROMPT_HASH = hashlib.sha256(SYSTEM_TEMPLATE.encode("utf-8")).hexdigest()


def format_span(span: SourceSpan) -> str:
    """The exact rendering of one span in the prompt (and in token counts)."""
    return f"[{span.span_id}] {span.text}"


def span_token_cost(span: SourceSpan) -> int:
    return config.count_tokens(format_span(span))


def context_token_count(spans: list[SourceSpan]) -> int:
    return sum(span_token_cost(span) for span in spans)


def pack_context(
    spans_with_scores: list[tuple[SourceSpan, float]],
    budget_tokens: int = config.CONTEXT_BUDGET_TOKENS,
) -> list[SourceSpan]:
    """Greedily pack ranked spans under the shared context-token budget.

    ``spans_with_scores`` is ranked best-first.  Spans are considered in
    rank order and included while the cumulative token cost of the exact
    prompt rendering (``[span_id] text``) stays within ``budget_tokens``;
    a span that does not fit is skipped and smaller lower-ranked spans may
    still be included.  Duplicate span IDs are included at most once.

    Edge case: if the single best span alone exceeds the budget it is
    included anyway (an answer with no evidence at all is worse than one
    over-budget span); callers can detect this via
    ``context_token_count(packed) > budget_tokens``.
    """
    packed: list[SourceSpan] = []
    seen: set[str] = set()
    used = 0
    for span, _score in spans_with_scores:
        if span.span_id in seen:
            continue
        cost = span_token_cost(span)
        if packed and used + cost > budget_tokens:
            continue
        # First span is always taken, even if it alone busts the budget.
        packed.append(span)
        seen.add(span.span_id)
        used += cost
        if used >= budget_tokens:
            break
    return packed


def build_prompt(hypothesis_text: str, packed_spans: list[SourceSpan]) -> tuple[str, str]:
    """Return (system, user). Identical for both arms; retrieval-agnostic."""
    if packed_spans:
        passages = "\n".join(format_span(span) for span in packed_spans)
    else:
        passages = "(no passages supplied)"
    user = (
        f"Hypothesis: {hypothesis_text}\n"
        f"\n"
        f"Passages from the agreement:\n"
        f"{passages}\n"
        f"\n"
        f"Classify the hypothesis as Entailment, Contradiction, or "
        f"NotMentioned based only on these passages, and cite the "
        f"supporting span IDs exactly as shown. Respond with JSON only."
    )
    return SYSTEM_TEMPLATE, user


def parse_answer(raw: dict, supplied_span_ids: set[str]) -> dict:
    """Validate one raw model reply against the supplied span inventory.

    Raises ``ValueError`` on an unknown label, a non-list evidence field,
    or evidence IDs that were not supplied.  For ``NotMentioned`` the
    evidence list is forced empty (the benchmark definition) and any
    spans the model returned are recorded as a limitation.
    """
    if not isinstance(raw, dict):
        raise ValueError(f"answer must be a JSON object, got {type(raw).__name__}")

    label = raw.get("label")
    if isinstance(label, list) and len(label) == 1:
        label = label[0]  # some models wrap the label in a list
    if isinstance(label, str):
        label = label.strip()
    if label not in LABELS:
        raise ValueError(f"unknown label {label!r}; expected one of {LABELS}")

    rationale = raw.get("rationale", "")
    if not isinstance(rationale, str):
        raise ValueError(f"rationale must be a string, got {type(rationale).__name__}")

    if "evidence_span_ids" not in raw:
        raise ValueError("answer is missing evidence_span_ids")
    evidence = raw["evidence_span_ids"]
    if not isinstance(evidence, list):
        raise ValueError(
            f"evidence_span_ids must be a list, got {type(evidence).__name__}")

    limitations: list[str] = []
    raw_limitations = raw.get("limitations", [])
    if raw_limitations is not None:
        if not isinstance(raw_limitations, list) or not all(
                isinstance(item, str) for item in raw_limitations):
            raise ValueError("limitations must be a list of strings")
        limitations.extend(raw_limitations)

    deduped: list[str] = []
    for span_id in evidence:
        if not isinstance(span_id, str):
            raise ValueError(f"evidence span id must be a string, got {span_id!r}")
        span_id = span_id.strip().strip("[]")
        if span_id not in supplied_span_ids:
            raise ValueError(
                f"evidence span id {span_id!r} was not among the supplied spans")
        if span_id not in deduped:
            deduped.append(span_id)

    if label == "NotMentioned":
        if deduped:
            limitations.append(
                "model returned evidence for NotMentioned; "
                f"discarded {deduped} per benchmark definition")
        deduped = []
    elif not deduped:
        limitations.append(f"{label} returned without supporting evidence spans")

    return {
        "label": label,
        "rationale": rationale.strip(),
        "evidence_span_ids": deduped,
        "limitations": limitations,
    }


def _merge_usage(usages: list[dict]) -> dict:
    merged = {"input_tokens": 0, "output_tokens": 0, "latency_s": 0.0,
              "cost_usd": 0.0, "model": config.ANSWER_MODEL}
    for usage in usages:
        for key in ("input_tokens", "output_tokens"):
            merged[key] += int(usage.get(key, 0))
        merged["latency_s"] += float(usage.get("latency_s", 0.0))
        merged["cost_usd"] += float(usage.get("cost_usd", 0.0))
        if usage.get("model"):
            merged["model"] = usage["model"]
    merged["latency_s"] = round(merged["latency_s"], 3)
    return merged


def answer_question(
    hypothesis_text: str,
    packed_spans: list[SourceSpan],
    purpose: str = "answer",
) -> dict:
    """Answer one hypothesis from packed spans via the shared answer model.

    On a parse/validation failure the model is retried ONCE with the error
    appended to the user prompt.  A second failure raises ``ValueError``;
    provider/transport errors propagate unchanged.  Usage from both
    attempts is summed so cost accounting never hides the retry.
    """
    system, user = build_prompt(hypothesis_text, packed_spans)
    supplied = {span.span_id for span in packed_spans}
    usages: list[dict] = []
    last_error: Exception | None = None

    for attempt in range(2):
        prompt = user if attempt == 0 else (
            user
            + f"\n\nYour previous reply was invalid: {last_error}. "
              "Reply again with a single valid JSON object only, using "
              "only span IDs shown above.")
        try:
            raw, usage = gemini.generate_json(system, prompt, purpose)
        except ValueError as exc:
            # Malformed JSON from the model: retryable parse failure.
            # (SpendCapExceeded / transport errors are RuntimeError and
            # propagate immediately.)
            last_error = exc
            continue
        usages.append(usage)
        try:
            parsed = parse_answer(raw, supplied)
        except ValueError as exc:
            last_error = exc
            continue
        return {
            **parsed,
            "usage": _merge_usage(usages),
            "attempts": attempt + 1,
            "prompt_hash": PROMPT_HASH,
            "supplied_span_ids": [span.span_id for span in packed_spans],
            "context_tokens": context_token_count(packed_spans),
        }

    raise ValueError(f"answer failed validation twice: {last_error}")
