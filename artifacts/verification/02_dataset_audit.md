# 02 — ContractNLI dataset audit

Generated from the canonical archive by `clausetrace.data.build_manifest`; counts below are computed, not hard-coded.

- Canonical source: <https://stanfordnlp.github.io/contract-nli/resources/contract-nli.zip>
- Dataset page: <https://stanfordnlp.github.io/contract-nli/>
- Paper: <https://aclanthology.org/2021.findings-emnlp.164/>
- Archive SHA-256: `e03fc77bbf8b53e2976a250e81d8a294bc3d5e5fb014521e477dee9340d6287b`
- Archive bytes: 65362913
- License/attribution: ContractNLI is released under CC BY 4.0 subject to the dataset terms; cite Koreeda and Manning, Findings of EMNLP 2021.
- Hypotheses: 17 (nda-1, nda-2, nda-3, nda-4, nda-5, nda-7, nda-8, nda-10, nda-11, nda-12, nda-13, nda-15, nda-16, nda-17, nda-18, nda-19, nda-20)
- Total documents: 607
- Total labelled examples: 10319

| Split | File | Documents | Examples | Entailment | Contradiction | NotMentioned | Spans/doc mean (max) | Chars/doc mean |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| train | `contract-nli/train.json` | 423 | 7191 | 3530 | 841 | 2820 | 77.77 (354) | 11049.3 |
| dev | `contract-nli/dev.json` | 61 | 1037 | 519 | 95 | 423 | 83.64 (255) | 12095.0 |
| test | `contract-nli/test.json` | 123 | 2091 | 968 | 220 | 903 | 81.8 (249) | 11218.2 |

## Leakage boundary

- `ContractInput` carries only contract_id, file_name, text, candidate span inventory (span_id/start/end/text), text_sha256, split. It has no label/annotation/gold field; `tests/test_data_eval.py` asserts the field set.
- Gold `choice` and gold evidence span IDs exist only on `GoldRecord`, which only evaluator code should consume.
- `ingestion_view()` is an explicit allow-list dict checked by `assert_no_gold()`; candidate `spans` are permitted, annotation objects are not.
- Span IDs are `f"{contract_id}:{index}"`; offsets are validated so `text[start:end] == span.text` for every span in every split.
- Per-split `ingestion_fingerprints_sha256` in `data/manifest.json` lets both arms prove identical text + span inventory per contract.

## Validation

- Duplicate contract IDs across splits: none
- Validation errors: none

## Hypotheses

- `nda-1` (Explicit identification): All Confidential Information shall be expressly identified by the Disclosing Party.
- `nda-2` (None-inclusion of non-technical information): Confidential Information shall only include technical information.
- `nda-3` (Inclusion of verbally conveyed information): Confidential Information may include verbally conveyed information.
- `nda-4` (Limited use): Receiving Party shall not use any Confidential Information for any purpose other than the purposes stated in Agreement.
- `nda-5` (Sharing with employees): Receiving Party may share some Confidential Information with some of Receiving Party's employees.
- `nda-7` (Sharing with third-parties): Receiving Party may share some Confidential Information with some third-parties (including consultants, agents and professional advisors).
- `nda-8` (Notice on compelled disclosure): Receiving Party shall notify Disclosing Party in case Receiving Party is required by law, regulation or judicial process to disclose any Confidential Information.
- `nda-10` (Confidentiality of Agreement): Receiving Party shall not disclose the fact that Agreement was agreed or negotiated.
- `nda-11` (No reverse engineering): Receiving Party shall not reverse engineer any objects which embody Disclosing Party's Confidential Information.
- `nda-12` (Permissible development of similar information): Receiving Party may independently develop information similar to Confidential Information.
- `nda-13` (Permissible acquirement of similar information): Receiving Party may acquire information similar to Confidential Information from a third party.
- `nda-15` (No licensing): Agreement shall not grant Receiving Party any right to Confidential Information.
- `nda-16` (Return of confidential information): Receiving Party shall destroy or return some Confidential Information upon the termination of Agreement.
- `nda-17` (Permissible copy): Receiving Party may create a copy of some Confidential Information in some circumstances.
- `nda-18` (No solicitation): Receiving Party shall not solicit some of Disclosing Party's representatives.
- `nda-19` (Survival of obligations): Some obligations of Agreement may survive termination of Agreement.
- `nda-20` (Permissible post-agreement possession): Receiving Party may retain some Confidential Information even after the return or destruction of Confidential Information.
