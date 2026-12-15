"""Tests for the shared answer layer + vector baseline. No paid calls:
gemini.generate_json / gemini.embed_texts are mocked throughout."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clausetrace import config
from clausetrace.answer import (
    LABELS,
    PROMPT_HASH,
    answer_question,
    build_prompt,
    context_token_count,
    pack_context,
    parse_answer,
)
from clausetrace.data import ContractInput, Hypothesis, SourceSpan, sha256_text
from clausetrace.vector_arm import VectorIndex


def make_contract(contract_id: int, span_texts: list[str]) -> ContractInput:
    text = "\n".join(span_texts)
    spans = []
    offset = 0
    for index, span_text in enumerate(span_texts):
        start = text.index(span_text, offset)
        spans.append(SourceSpan(
            span_id=f"{contract_id}:{index}", index=index,
            start=start, end=start + len(span_text), text=span_text))
        offset = start + len(span_text)
    return ContractInput(
        contract_id=contract_id, file_name=f"c{contract_id}.pdf", text=text,
        spans=tuple(spans), text_sha256=sha256_text(text), split="dev")


def fake_embed(texts, task_type="RETRIEVAL_DOCUMENT", purpose="embed"):
    """Deterministic keyword embeddings, dim 4. No network, no cost."""
    vectors = []
    for text in texts:
        low = text.lower()
        if "surviv" in low or "termination" in low:
            vectors.append([1.0, 0.0, 0.0, 0.0])
        elif "confidential" in low:
            vectors.append([0.0, 1.0, 0.0, 0.0])
        elif "payment" in low or "fee" in low:
            vectors.append([0.0, 0.0, 1.0, 0.0])
        else:
            vectors.append([0.0, 0.0, 0.0, 1.0])
    return vectors


USAGE = {"input_tokens": 100, "output_tokens": 20, "latency_s": 0.5,
         "cost_usd": 0.001, "model": config.ANSWER_MODEL}


class TestPackContext(unittest.TestCase):
    def setUp(self):
        self.contract = make_contract(7, [
            "Alpha obligation applies to the receiving party here.",
            "Beta exception for information already known publicly.",
            "Gamma survival clause after termination of agreement.",
            "Delta short.",
        ])
        self.ranked = [(span, 1.0 - i * 0.1)
                       for i, span in enumerate(self.contract.spans)]

    def test_budget_respected_and_rank_order(self):
        costs = [context_token_count([span]) for span, _ in self.ranked]
        budget = costs[0] + costs[1]
        packed = pack_context(self.ranked, budget)
        self.assertLessEqual(context_token_count(packed), budget)
        self.assertEqual([s.span_id for s in packed],
                         [s.span_id for s, _ in self.ranked[:len(packed)]])
        self.assertEqual(packed[0].span_id, "7:0")

    def test_oversized_span_skipped_smaller_later_span_packed(self):
        contract = make_contract(8, [
            "First ranked span about confidentiality duties.",
            "word " * 400,
            "tiny span.",
        ])
        ranked = [(contract.spans[0], 0.9), (contract.spans[1], 0.8),
                  (contract.spans[2], 0.7)]
        budget = (context_token_count([contract.spans[0]])
                  + context_token_count([contract.spans[2]]))
        packed = pack_context(ranked, budget)
        # The huge second span cannot fit and is skipped; the tiny
        # lower-ranked span still fits in the remaining budget.
        self.assertEqual([s.span_id for s in packed], ["8:0", "8:2"])
        self.assertLessEqual(context_token_count(packed), budget)

    def test_first_span_alone_over_budget_still_included(self):
        big = make_contract(9, ["word " * 400])
        packed = pack_context([(big.spans[0], 1.0)], budget_tokens=10)
        self.assertEqual([s.span_id for s in packed], ["9:0"])
        self.assertGreater(context_token_count(packed), 10)

    def test_empty_and_duplicates(self):
        self.assertEqual(pack_context([], 100), [])
        span = self.contract.spans[0]
        packed = pack_context([(span, 1.0), (span, 0.5)], 10_000)
        self.assertEqual(len(packed), 1)


class TestPromptAndParse(unittest.TestCase):
    def setUp(self):
        self.contract = make_contract(7, [
            "Confidentiality obligations survive termination.",
            "The receiving party shall not disclose confidential data.",
        ])
        self.supplied = {s.span_id for s in self.contract.spans}

    def test_prompt_is_retrieval_agnostic_and_lists_spans(self):
        system, user = build_prompt(
            "Some obligations may survive termination.",
            list(self.contract.spans))
        self.assertNotIn("graph", system.lower())
        self.assertNotIn("vector", system.lower())
        self.assertIn("[7:0] Confidentiality obligations survive", user)
        self.assertIn("Some obligations may survive termination.", user)
        self.assertEqual(len(PROMPT_HASH), 64)

    def test_parse_valid_and_dedupes(self):
        parsed = parse_answer(
            {"label": "Entailment", "rationale": "Survival clause.",
             "evidence_span_ids": ["7:0", "7:0", "[7:1]"]},
            self.supplied)
        self.assertEqual(parsed["label"], "Entailment")
        self.assertEqual(parsed["evidence_span_ids"], ["7:0", "7:1"])
        self.assertEqual(parsed["limitations"], [])

    def test_parse_rejects_unknown_label(self):
        with self.assertRaises(ValueError):
            parse_answer({"label": "Probably", "rationale": "",
                          "evidence_span_ids": []}, self.supplied)

    def test_parse_rejects_unsupplied_evidence(self):
        with self.assertRaises(ValueError):
            parse_answer({"label": "Entailment", "rationale": "",
                          "evidence_span_ids": ["7:99"]}, self.supplied)
        with self.assertRaises(ValueError):
            parse_answer({"label": "Entailment", "rationale": "",
                          "evidence_span_ids": ["999:0"]}, self.supplied)

    def test_parse_rejects_non_list_evidence(self):
        with self.assertRaises(ValueError):
            parse_answer({"label": "Entailment", "rationale": "",
                          "evidence_span_ids": "7:0"}, self.supplied)

    def test_not_mentioned_empties_evidence_with_limitation(self):
        parsed = parse_answer(
            {"label": "NotMentioned", "rationale": "Not addressed.",
             "evidence_span_ids": ["7:0"]},
            self.supplied)
        self.assertEqual(parsed["evidence_span_ids"], [])
        self.assertTrue(any("NotMentioned" in note
                            for note in parsed["limitations"]))

    def test_labels_constant(self):
        self.assertEqual(LABELS,
                         ("Entailment", "Contradiction", "NotMentioned"))


class TestAnswerQuestion(unittest.TestCase):
    def setUp(self):
        self.contract = make_contract(7, [
            "Confidentiality obligations survive termination.",
            "The receiving party shall not disclose confidential data.",
        ])
        self.spans = list(self.contract.spans)

    def test_answer_success_first_try(self):
        good = {"label": "Entailment", "rationale": "Survival clause.",
                "evidence_span_ids": ["7:0"]}
        with patch("clausetrace.gemini.generate_json",
                   return_value=(good, dict(USAGE))) as mock:
            result = answer_question("Obligations survive termination.",
                                     self.spans)
        mock.assert_called_once()
        self.assertEqual(result["label"], "Entailment")
        self.assertEqual(result["evidence_span_ids"], ["7:0"])
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["usage"]["input_tokens"], 100)
        self.assertEqual(result["prompt_hash"], PROMPT_HASH)
        self.assertEqual(result["supplied_span_ids"], ["7:0", "7:1"])

    def test_answer_retry_then_success(self):
        bad = {"label": "Entailment", "rationale": "",
               "evidence_span_ids": ["7:42"]}  # not supplied
        good = {"label": "Entailment", "rationale": "Survival clause.",
                "evidence_span_ids": ["7:0"]}
        with patch("clausetrace.gemini.generate_json",
                   side_effect=[(bad, dict(USAGE)),
                                (good, dict(USAGE))]) as mock:
            result = answer_question("Obligations survive termination.",
                                     self.spans)
        self.assertEqual(mock.call_count, 2)
        # Retry prompt carries the validation error as feedback.
        retry_user = mock.call_args_list[1].args[1]
        self.assertIn("previous reply was invalid", retry_user)
        self.assertEqual(result["attempts"], 2)
        # Usage from both attempts is summed, never hidden.
        self.assertEqual(result["usage"]["input_tokens"], 200)
        self.assertEqual(result["label"], "Entailment")

    def test_answer_second_failure_raises(self):
        bad = {"label": "Maybe", "rationale": "", "evidence_span_ids": []}
        with patch("clausetrace.gemini.generate_json",
                   side_effect=[(bad, dict(USAGE)), (bad, dict(USAGE))]):
            with self.assertRaises(ValueError):
                answer_question("Obligations survive termination.", self.spans)


class TestVectorArm(unittest.TestCase):
    def setUp(self):
        self.contract_a = make_contract(7, [
            "Confidentiality obligations survive termination of this agreement.",
            "The receiving party shall keep confidential information secret.",
            "Payment of the fee is due within thirty days of invoice.",
            "This agreement is governed by the laws of the state.",
        ])
        # Contract B has a perfect keyword match that must never leak into A.
        self.contract_b = make_contract(8, [
            "Survival after termination is expressly agreed by both parties.",
        ])
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "vectors.npz"

    def tearDown(self):
        self.tmp.cleanup()

    def build_index(self):
        with patch("clausetrace.gemini.embed_texts",
                   side_effect=fake_embed) as mock:
            index = VectorIndex.build(
                [self.contract_a, self.contract_b], self.cache)
        return index, mock

    def test_retrieve_only_own_contract_spans(self):
        index, _ = self.build_index()
        with patch("clausetrace.gemini.embed_texts", side_effect=fake_embed):
            packed, info = index.retrieve(
                self.contract_a, "Some obligations may survive termination.")
        self.assertTrue(packed)
        self.assertEqual(packed[0].span_id, "7:0")
        self.assertTrue(all(s.span_id.startswith("7:") for s in packed))
        self.assertNotIn("8:0", info["candidate_span_ids"])
        self.assertEqual(info["retrieved_span_ids"],
                         [s.span_id for s in packed])
        self.assertEqual(len(info["scores"]), len(packed))
        self.assertGreaterEqual(info["scores"][0], info["scores"][-1])
        self.assertIn("retrieval_latency_s", info)

    def test_retrieve_respects_budget(self):
        index, _ = self.build_index()
        budget = context_token_count([self.contract_a.spans[0]])
        packed, info = index.retrieve(
            self.contract_a, "obligations survive termination",
            budget_tokens=budget, query_vec=[1.0, 0.0, 0.0, 0.0])
        self.assertLessEqual(info["context_tokens"], budget)
        self.assertEqual([s.span_id for s in packed], ["7:0"])

    def test_cache_hit_and_inventory_change_rebuilds(self):
        index, mock = self.build_index()
        self.assertFalse(index.build_info["cache_hit"])
        self.assertEqual(mock.call_count, 1)

        with patch("clausetrace.gemini.embed_texts",
                   side_effect=fake_embed) as mock2:
            cached = VectorIndex.build(
                [self.contract_a, self.contract_b], self.cache)
        self.assertTrue(cached.build_info["cache_hit"])
        mock2.assert_not_called()

        changed = make_contract(7, ["Completely different survival text."])
        with patch("clausetrace.gemini.embed_texts",
                   side_effect=fake_embed) as mock3:
            rebuilt = VectorIndex.build([changed, self.contract_b], self.cache)
        self.assertFalse(rebuilt.build_info["cache_hit"])
        self.assertEqual(mock3.call_count, 1)

    def test_embed_hypotheses(self):
        hypotheses = [
            Hypothesis("nda-1", "Survival",
                       "Some obligations may survive termination."),
            Hypothesis("nda-2", "Payment", "A payment fee is required."),
        ]
        with patch("clausetrace.gemini.embed_texts",
                   side_effect=fake_embed) as mock:
            vecs = VectorIndex.embed_hypotheses(hypotheses)
        mock.assert_called_once()
        self.assertEqual(set(vecs), {"nda-1", "nda-2"})
        self.assertEqual(vecs["nda-1"], [1.0, 0.0, 0.0, 0.0])
        self.assertEqual(vecs["nda-2"], [0.0, 0.0, 1.0, 0.0])

    def test_retrieve_unknown_contract_raises(self):
        index, _ = self.build_index()
        stranger = make_contract(999, ["Survival after termination."])
        with self.assertRaises(KeyError):
            index.retrieve(stranger, "survive termination",
                           query_vec=[1.0, 0.0, 0.0, 0.0])


if __name__ == "__main__":
    unittest.main()
