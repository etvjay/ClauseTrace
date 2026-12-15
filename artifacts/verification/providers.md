# Providers — LLM + embedding path (Quartermaster, 2026-12-14 ~21:50 WAT)

## Recommendation

- **Answer model (both arms) + graph-extraction model: `gemini-3.1-flash-lite`** via the existing `custom.gemini` connector. One provider, one model for extraction and answering (spec-preferred parity), cheapest reliable option that was live-tested tonight.
- **Embeddings: `gemini-embedding-001`** via the same connector (`batchEmbedContents`, 100 texts/request, `outputDimensionality: 768`, normalize vectors client-side at 768 dims).
- **Estimated total for dev + full official test: ~$4.57** (estimate, assumptions below). Ask Jason to approve a **$10 spend cap** to cover retries/thinking-token overrun.
- **Fallback:** Nebius `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` (only model on the account), ~$9.63 for the same workload, but it reasons by default and has no embedding model. Use only if Gemini quota/billing blocks.
- Cheaper still on paper: `gemini-2.5-flash-lite` (~$1.67 total), listed for the key, but it is legacy/restricted to prior 2.5 users and was **not** live-tested tonight (one-call-per-provider limit). Only switch if the first dev call succeeds *before* freezing config; do not switch mid-run.

## Live checks run tonight (2026-12-14, ~21:47 WAT)

No secret values were read or recorded. Env-var check by name only: **no** `NEBIUS_*`, `GEMINI_*`, `GOOGLE_*`, `OPENAI_*`, or `ANTHROPIC_*` variables are present in this VM's environment. Access is only through the connector surrogate mechanism (below).

| Check | Result |
|---|---|
| Nebius `models` | HTTP 200, exactly one model: `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` (no embedding model, no non-fast variant) |
| Nebius chat, `max_tokens=5`, prompt "Reply with exactly: OK" | HTTP 200 in **4.46 s** wall (incl. process start); usage prompt 35 / completion 5, **all 5 completion tokens were reasoning tokens, `content: null`, `finish_reason: length`** |
| Gemini `models --page-size 100` | Lists `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite`, `gemini-embedding-001`, `gemini-embedding-2`, among others |
| Gemini generate, `gemini-3.1-flash-lite`, "Reply with exactly: OK" | Replied `OK` in **3.47 s** wall (incl. process start). Helper does not print usage, so no token counts recorded |

Key Nebius warning: it is a reasoning model by default. A small `max_tokens` is eaten by reasoning and returns empty content. If Nebius is used, either set `chat_template_kwargs: {"enable_thinking": false}` (reported to work on Token Factory reasoning models; unverified on this model) or budget `max_tokens` >= 1024 for answers and count reasoning tokens in cost. This alone makes Nebius cost/latency less predictable than Gemini for 6,256 structured calls.

## How code calls each provider without seeing raw keys

Both connectors use `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`: the script gets an `hsurr:` surrogate, places it where the provider expects the key, and Muse swaps in the real credential only on egress to the registered host. The raw key never enters the process, files, or logs. **Do not** put keys in env vars, code, or config; do not ask Jason to paste one.

The shipped helper CLIs are too limited for the benchmark (Nebius helper: single user prompt, no temperature/system/structured output, 30 s timeout; Gemini helper: no generation config, no usage output, no embeddings). Benchmark code should import the same surrogate functions directly, exactly as the helpers do:

```python
import sys, json, urllib.request
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, url_with_surrogate_query_param, read_json_response

# Nebius (OpenAI-compatible, bearer surrogate, host-locked)
req = urllib.request.Request(
    "https://api.tokenfactory.eu-south1.nebius.com/v1/chat/completions",
    data=json.dumps({...}).encode(), method="POST",
    headers={"Content-Type": "application/json"})
add_surrogate_to_request(req, "custom.nebius",
                         allowed_hosts=["api.tokenfactory.eu-south1.nebius.com"])

# Gemini (surrogate as ?key= query param, host-locked)
url = url_with_surrogate_query_param(
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent",
    "custom.gemini", allowed_hosts=["generativelanguage.googleapis.com"])
```

Rules carried from both CONNECTOR.md files: keep redirects disabled on authenticated requests; on 401/403 first check the surrogate was attached and the host matches; only reconnect via `credentials.request_api_access` if a credentialed request is still rejected. Gemini helper also strips bracketed IPv6 entries from `NO_PROXY` before calling; copy that sanitization or urllib can fail before sending.

Endpoints the benchmark needs (all on the registered Gemini host, so the same surrogate works):
- `POST /v1beta/models/gemini-3.1-flash-lite:generateContent` with `generationConfig` (temperature 0, `maxOutputTokens`, `responseMimeType: application/json` + `responseSchema`, minimal thinking) and read `usageMetadata` for token accounting.
- `POST /v1beta/models/gemini-embedding-001:batchEmbedContents` with up to 100 sub-requests, each `{"model": "models/gemini-embedding-001", "content": {"parts": [{"text": ...}]}, "taskType": "RETRIEVAL_DOCUMENT", "outputDimensionality": 768}`. Query side: `embedContent` with `taskType: RETRIEVAL_QUERY`. 15,200 spans = 152 batch requests. Note: at 768 dims Google does not pre-normalize; L2-normalize before cosine.

## Embeddings: options

- **Nebius: none.** The account's model list contains only the DeepSeek chat model. Nebius cannot serve the vector baseline.
- **Gemini: yes.** `gemini-embedding-001` at $0.15/1M tokens (paid tier; free tier exists but with tight limits, see below), 2,048-token input limit per text (spans are far below), batch cap 100. `gemini-embedding-2` also listed at $0.20/1M; no reason to pay more tonight.
- **Local: feasible but not worth it tonight.** VM: 4 CPU, 7.8 GiB RAM total with only ~0.8 GiB available at check time, 137 GB free disk, Python 3.12.3, numpy present; `fastembed`, `sentence-transformers`, `onnxruntime`, `torch`, `sklearn` all absent. A small ONNX model (e.g. bge-small/MiniLM via fastembed, ~100-500 MB download) would run on CPU for 15,200 short spans in minutes and cost $0, but install + download + RAM pressure alongside HydraDB/SelfGraph is real risk for saving **$0.08** of Gemini embedding spend. Keep local embeddings only as an emergency fallback if Gemini quota dies; if used, it changes the baseline's embedding model and must be recorded as a protocol deviation, with dev+test re-embedded consistently.

## Cost estimate (ESTIMATE, not measured)

Assumptions per brief: answer calls dev 1,037x2 + test 2,091x2 = **6,256 calls** at ~1,800 input / 120 output tokens; graph extraction **184 contracts** (61 dev + 123 test) at ~3,000 in / 1,500 out; embeddings **~15,200 spans** at ~35 tokens. Totals: answer 11.26M in / 0.75M out; extraction 0.55M in / 0.28M out; embeddings 0.53M tokens. No caching discounts assumed; retries, failed parses, and thinking tokens excluded (see sensitivity).

Prices (per 1M tokens, checked 2026-12-14 against Dec 2026 listings): Gemini 3.1 Flash-Lite $0.25 in / $1.50 out; Gemini 2.5 Flash-Lite $0.10 / $0.40; Gemini Embedding 001 $0.15; Nebius DeepSeek V4.1 Flash 1017 **fast** $0.60 / $2.40 (the non-fast $0.30/$1.20 variant is not on Jason's account). Sources: Google Gemini API pricing page as read 2026-12-04/13 by secondary listings; Nebius Token Factory `models_info` as read 2026-12-07/14. Label: estimates from published list prices, not provider invoices.

| Route | Answer calls | Extraction | Embeddings | Total (est.) |
|---|---|---|---|---|
| **Gemini 3.1 Flash-Lite + gemini-embedding-001 (recommended)** | $3.94 | $0.55 | $0.08 | **$4.57** |
| Gemini 2.5 Flash-Lite + gemini-embedding-001 (untested, legacy) | $1.43 | $0.17 | $0.08 | $1.67 |
| Nebius DeepSeek V4.1 Flash fast + Gemini embeddings | $8.56 | $0.99 | $0.08 | $9.63 |

Sensitivity: the output-token assumption is the swing factor. If thinking/reasoning pushes answer output from 120 to 600 tokens/call, add ~$4.50 on Gemini 3.1 Flash-Lite and ~$7.21 on Nebius fast. Mitigation: minimal thinking setting, `maxOutputTokens` cap, strict JSON schema, temperature 0. A $10 approved cap covers the recommended route with ~2x headroom; $15 covers the Nebius fallback.

## Rate limits and finishing the test run in <1 h

Test arm workload: 4,182 answer calls + 123 extraction calls. In 60 minutes that is ~70 answer calls/min sustained, ~7.53M input tokens for answers alone. At the observed ~3.5 s/call, concurrency 8 gives ~137 calls/min theoretical; **concurrency 12-16 with a token-bucket limiter and exponential backoff on 429/503** is the right shape, checkpointing every prediction to disk so a crash or quota wall never loses completed work.

- **Gemini:** exact limits are account-tier-specific and only visible in AI Studio. Published readings: free tier Flash-Lite ~10-15 RPM and **500 requests/day**, which would make 6,256 calls impossible; paid Tier 1 readings are ~4,000 RPM / 4M input TPM / 150K RPD, far above this workload, with a spend-based limit of $10 per rolling 10 minutes on Tier 1. Embedding free tier ~100 RPM / 30K TPM / 1,000 RPD (152 batch requests fits RPM/RPD but 0.53M tokens at 30K TPM takes ~18 min); Tier 1 embedding ~3,000 RPM / 1M TPM. **Unknown tonight: which tier Jason's key is on.** The successful test call does not prove paid tier.
- **Nebius:** dynamic limits, baseline example 60 RPM / 400K TPM, rising 20% per 15-min window at >=80% utilization up to 20x; over-limit returns 429 with `x-ratelimit-remaining-*` headers. At a 60 RPM baseline, 4,182 test calls need >=70 min on rate limit alone, before reasoning latency. Another reason Nebius is fallback, not primary.
- Do not use either provider's async Batch API tonight: ~50% cheaper but turnaround is not deadline-safe.
- Practical guardrails: start dev at concurrency 8, watch 429s, ramp to 16; treat 503 (Gemini overload) as retry-later, max 3 retries with jitter; record per-call latency, usage, and errors; never map a failed call to `NotMentioned`.

## Blockers needing Jason

1. **Spend approval:** approve ~$10 cap for Gemini (recommended route est. $4.57). No key needs to be supplied; the connector already works.
2. **Gemini billing tier confirmation:** is the stored Gemini key on a paid tier? If it is free tier, the 500 RPD ceiling kills the full run and Jason must enable billing in AI Studio (or approve the Nebius fallback + its budget, accepting the 60 RPM baseline risk). This is the single biggest provider risk tonight.
3. **Nebius budget** only if fallback is invoked: confirm the fresh Token Factory key has >= ~$15 headroom.
4. Nothing else: no new accounts, keys, or installs needed for the recommended route.
