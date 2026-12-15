"""Dataset + evaluator tests.  Runs under pytest or plain unittest:

    PYTHONPATH=src python3 -m unittest tests.test_data_eval -v
    PYTHONPATH=src python3 tests/test_data_eval.py
"""

import dataclasses
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clausetrace.data import (  # noqa: E402
    FORBIDDEN_INGESTION_KEYS,
    ContractInput,
    GoldRecord,
    assert_no_gold,
    build_manifest,
    ingestion_view,
    load_split,
    validate_offsets,
)
from clausetrace.evaluate import evaluate_predictions, replay  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def tiny_split_json():
    text = "Alpha binds Beta. Gamma is excepted. Delta survives termination."
    spans = [[0, 17], [18, 36], [37, 64]]
    assert [text[s:e] for s, e in spans] == [
        "Alpha binds Beta.",
        "Gamma is excepted.",
        "Delta survives termination.",
    ]
    return {
        "documents": [
            {
                "id": 7,
                "file_name": "tiny.pdf",
                "text": text,
                "spans": spans,
                "annotation_sets": [
                    {
                        "annotations": {
                            "nda-1": {"choice": "Entailment", "spans": [0, 2]},
                            "nda-2": {"choice": "NotMentioned", "spans": []},
                        }
                    }
                ],
            }
        ],
        "labels": {
            "nda-1": {"short_description": "Survival", "hypothesis": "Some obligations survive."},
            "nda-2": {"short_description": "Copy", "hypothesis": "A copy may be made."},
        },
    }


def write_tiny_zip(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for split in ("train", "dev", "test"):
            archive.writestr(f"contract-nli/{split}.json", json.dumps(tiny_split_json()))
    return path


class TestLeakageBoundary(unittest.TestCase):
    def test_contract_input_has_no_gold_fields(self):
        field_names = {f.name for f in dataclasses.fields(ContractInput)}
        self.assertEqual(
            field_names,
            {"contract_id", "file_name", "text", "spans", "text_sha256", "split"},
        )
        self.assertTrue(field_names.isdisjoint(FORBIDDEN_INGESTION_KEYS))
        for forbidden in ("choice", "annotations", "annotation_sets", "gold_span_ids", "label"):
            self.assertFalse(hasattr(ContractInput, forbidden))

    def test_ingestion_view_excludes_annotations(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = load_split(write_tiny_zip(Path(tmp) / "tiny.zip"), "dev")
            contract = data.contracts[0]
            view = ingestion_view(contract)
            assert_no_gold(view)  # must not raise
            blob = json.dumps(view)
            self.assertNotIn("Entailment", blob)
            self.assertNotIn("choice", blob)
            self.assertEqual(
                [s["span_id"] for s in view["spans"]], ["7:0", "7:1", "7:2"]
            )
            # Gold exists, but only on the separate evaluator type.
            self.assertEqual(data.gold[0].choice, "Entailment")
            self.assertEqual(data.gold[0].gold_span_ids, ("7:0", "7:2"))

    def test_assert_no_gold_rejects_nested_gold(self):
        with self.assertRaises(ValueError):
            assert_no_gold({"contract_id": 1, "meta": {"choice": "Entailment"}})
        with self.assertRaises(ValueError):
            assert_no_gold({"annotation_sets": []})
        # Candidate span inventory is a permitted non-label input.
        assert_no_gold({"spans": [{"span_id": "1:0", "start": 0, "end": 3, "text": "abc"}]})


class TestLoadingAndOffsets(unittest.TestCase):
    def test_load_from_zip_and_dir_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            from_zip = load_split(write_tiny_zip(root / "tiny.zip"), "test")
            extracted = root / "contract-nli"
            extracted.mkdir()
            (extracted / "test.json").write_text(json.dumps(tiny_split_json()))
            from_dir = load_split(root, "test")
            self.assertEqual(from_zip.contracts, from_dir.contracts)
            self.assertEqual(from_zip.gold, from_dir.gold)
            self.assertEqual([h.hypothesis_id for h in from_zip.hypotheses], ["nda-1", "nda-2"])

    def test_offset_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = load_split(write_tiny_zip(Path(tmp) / "t.zip"), "train").contracts[0]
            self.assertEqual(validate_offsets(contract), [])
            for span in contract.spans:
                self.assertEqual(contract.text[span.start : span.end], span.text)
            broken = dataclasses.replace(
                contract,
                spans=(dataclasses.replace(contract.spans[0], end=5),) + contract.spans[1:],
            )
            self.assertTrue(validate_offsets(broken))

    def test_manifest_counts_from_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = build_manifest(write_tiny_zip(Path(tmp) / "tiny.zip"))
            self.assertEqual(manifest["total_documents"], 3)
            self.assertEqual(manifest["hypothesis_count"], 2)
            self.assertEqual(manifest["splits"]["test"]["labelled_examples"], 2)
            self.assertEqual(
                manifest["splits"]["test"]["label_distribution"],
                {"Entailment": 1, "Contradiction": 0, "NotMentioned": 1},
            )
            # Same contract id in every tiny split must be flagged.
            self.assertEqual(manifest["duplicate_contract_ids"], [7])
            self.assertTrue(any("multiple splits" in e for e in manifest["validation_errors"]))


def gold_fixture():
    return [
        GoldRecord(1, "nda-1", "h1", "Entailment", ("1:0", "1:1"), "dev"),
        GoldRecord(2, "nda-1", "h1", "Contradiction", ("2:0",), "dev"),
        GoldRecord(3, "nda-1", "h1", "NotMentioned", (), "dev"),
        GoldRecord(4, "nda-1", "h1", "Entailment", ("4:0",), "dev"),
    ]


class TestMetricsHandComputed(unittest.TestCase):
    def test_classification_and_evidence(self):
        predictions = [
            # correct label; evidence 1 TP + 1 FP
            {"contract_id": 1, "hypothesis_id": "nda-1", "label": "Entailment",
             "evidence_span_ids": ["1:0", "1:2"]},
            # wrong label (gold Contradiction); evidence counts as FP-free
            # because predicted label is NotMentioned but gold is positive:
            # gold span 2:0 is an FN, predicted span 2:0 would be a TP, so
            # use a different span to keep the hand computation honest.
            {"contract_id": 2, "hypothesis_id": "nda-1", "label": "NotMentioned",
             "evidence_span_ids": []},
            # correct label, but non-empty evidence on NotMentioned gold
            {"contract_id": 3, "hypothesis_id": "nda-1", "label": "NotMentioned",
             "evidence_span_ids": ["3:0"]},
            # failed prediction: wrong, never rewritten as NotMentioned
            {"contract_id": 4, "hypothesis_id": "nda-1", "label": None,
             "evidence_span_ids": ["4:0"], "error": "provider timeout"},
        ]
        m = evaluate_predictions(gold_fixture(), predictions)
        self.assertEqual(m["total"], 4)
        self.assertEqual(m["correct"], 2)
        self.assertAlmostEqual(m["accuracy"], 0.5)
        # Entailment: TP1 FP0 FN1 -> P1 R.5 F1 2/3
        self.assertAlmostEqual(m["per_class"]["Entailment"]["f1"], 2 / 3)
        # Contradiction: TP0 FP0 FN1 -> all zero
        self.assertEqual(m["per_class"]["Contradiction"]["f1"], 0.0)
        # NotMentioned: TP1 FP1 FN0 -> P.5 R1 F1 2/3
        self.assertAlmostEqual(m["per_class"]["NotMentioned"]["precision"], 0.5)
        self.assertAlmostEqual(m["macro_f1"], (2 / 3 + 0 + 2 / 3) / 3)
        self.assertEqual(m["failed_predictions"], 1)
        self.assertEqual(m["confusion"]["Entailment"]["__failed__"], 1)
        # Evidence over positive gold only: TP1 (1:0), FP1 (1:2),
        # FN3 (1:1, 2:0, 4:0; failed prediction earns no credit).
        ev = m["evidence"]
        self.assertEqual((ev["tp"], ev["fp"], ev["fn"]), (1, 1, 3))
        self.assertAlmostEqual(ev["precision"], 0.5)
        self.assertAlmostEqual(ev["recall"], 0.25)
        self.assertAlmostEqual(ev["f1"], 1 / 3)
        self.assertEqual(ev["positive_cases"], 3)
        self.assertEqual(ev["not_mentioned_cases"], 1)
        self.assertEqual(ev["not_mentioned_predicted_empty"], 0)
        self.assertEqual(ev["not_mentioned_empty_rate"], 0.0)

    def test_missing_duplicate_unknown_and_replay(self):
        predictions = [
            {"contract_id": 1, "hypothesis_id": "nda-1", "label": "Entailment",
             "evidence_span_ids": ["1:0", "1:1"]},
            {"contract_id": 1, "hypothesis_id": "nda-1", "label": "Contradiction",
             "evidence_span_ids": []},  # duplicate: ignored, first wins
            {"contract_id": 99, "hypothesis_id": "nda-1", "label": "Entailment",
             "evidence_span_ids": []},  # unknown gold key
            {"contract_id": 3, "hypothesis_id": "nda-1", "label": "NotMentioned",
             "evidence_span_ids": []},
            # contracts 2 and 4 missing entirely
        ]
        m = evaluate_predictions(gold_fixture(), predictions)
        self.assertEqual(m["correct"], 2)
        self.assertEqual(m["missing_predictions"], 2)
        self.assertEqual(m["failed_predictions"], 2)
        self.assertEqual(m["duplicate_predictions"], 1)
        self.assertEqual(m["unknown_predictions"], 1)
        self.assertEqual(m["evidence"]["not_mentioned_empty_rate"], 1.0)
        self.assertAlmostEqual(m["evidence"]["precision"], 1.0)
        self.assertAlmostEqual(m["evidence"]["recall"], 0.5)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "predictions.jsonl"
            path.write_text("\n".join(json.dumps(p) for p in predictions) + "\n")
            self.assertEqual(replay(gold_fixture(), path), m)


@unittest.skipUnless(
    (REPO / "data" / "contract-nli.zip").exists(),
    "canonical archive not present in data/ (gitignored)",
)
class TestRealArchive(unittest.TestCase):
    def test_official_splits(self):
        manifest = build_manifest(REPO / "data" / "contract-nli.zip")
        self.assertEqual(
            manifest["archive_sha256"],
            "e03fc77bbf8b53e2976a250e81d8a294bc3d5e5fb014521e477dee9340d6287b",
        )
        self.assertEqual(manifest["validation_errors"], [])
        self.assertEqual(manifest["duplicate_contract_ids"], [])
        self.assertEqual(manifest["hypothesis_count"], 17)
        self.assertEqual(
            {s: manifest["splits"][s]["documents"] for s in ("train", "dev", "test")},
            {"train": 423, "dev": 61, "test": 123},
        )
        self.assertEqual(manifest["splits"]["test"]["labelled_examples"], 2091)
        test = load_split(REPO / "data" / "contract-nli.zip", "test")
        self.assertEqual(len(test.gold), 2091)
        for contract in test.contracts:
            assert_no_gold(ingestion_view(contract))


if __name__ == "__main__":
    unittest.main(verbosity=2)
