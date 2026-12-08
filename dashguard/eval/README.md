# dashguard.eval

Runs models on a **blind task pack**, scores every answer **deterministically** (no LLM judge) against
the hidden reference answers, and aggregates metrics. Public API (`from dashguard.eval import ...`):

| function | purpose |
|---|---|
| `build_prompt(item, condition)`, `PROMPT_VERSION="v1"`, `prompt_sha256` | exact prompt text (question + fixed JSON response block) |
| `parse_answer(raw, item)` | tolerant JSON extraction and normalisation, `None` = unusable reply |
| `get_provider(name, **kw)` | `anthropic`, `openai`, `gemini`, `file`, `mock`, `baseline:<name>` |
| `run_eval(blind_dir, provider, model, out_dir, condition, limit, concurrency, resume)` | writes `responses.jsonl` + `run_meta.json`, returns the responses path |
| `export_text_layer_pack(dataset_dir, out_dir)` | blind text-only pack for the `text_layer` condition |
| `export_prompt_pack`, `import_answers` | run tasks out of band (e.g. Claude Code) and import the answers |
| `score_responses(tasks_jsonl, responses_jsonl, out_dir)` | writes `scores.jsonl` + `metrics.json`, returns `out_dir` |
| `compute_metrics(tasks, scores)` | `{"schema", "runs": [...], "mock_runs": [...]}` |

Conditions: `image` (image + question), `question_only` (no image), `text_layer` (no image; the printed
text of the dashboard in reading order). Evaluated models only ever see a `BlindItem`: the runner never
reads `tasks.jsonl`, and `build_prompt` raises `TypeError` for a `Task`.

## Real runs with API keys

```bash
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY / GEMINI_API_KEY (GOOGLE_API_KEY is a fallback)
pip install anthropic openai google-genai
```
```python
from dashguard.eval import run_eval, score_responses
resp = run_eval("run/dataset/blind", "anthropic", "<model-id>", "run/results/anthropic__<model-id>__image",
                condition="image", concurrency=4)           # resumable: re-run the same call to continue
score_responses("run/dataset/tasks.jsonl", resp, "run/results/anthropic__<model-id>__image")
```
Use one `out_dir` per (provider, model, condition) (`run_dir_name(...)` builds the name); mixing raises.
Model ids are passed through untouched. Provider kwargs go through `provider_kwargs={...}`:
`anthropic` (`effort="medium"`, `thinking={...}`), `openai` (`api="responses"|"chat"`, `base_url=` for
compatible servers, `image_detail`), all (`temperature`, `max_tokens`, `timeout`, `max_attempts`).

* Temperature 0 is requested. Newer Claude models/SDKs and OpenAI reasoning models reject it: the first
  rejection switches it off for the run and responses record `temperature = -1` (= provider default).
* Transient errors (429/5xx/timeouts) are retried with exponential backoff (tenacity); other failures are
  stored in `ModelResponse.error` and the run continues. A rerun retries only errored/missing tasks.
  Missing SDK/key raises up front naming the env var.
* The three SDK integrations were checked against the real SDKs with a local fake HTTP server
  (anthropic 2.17, openai 3.8, google-genai 3.7), never against the live APIs.

## Without keys: the `file` provider

```python
from dashguard.eval import export_prompt_pack, import_answers
export_prompt_pack("run/dataset/blind", "prompts.jsonl")      # {task_id, image, prompt} per line
# ... answer each task elsewhere, write {"task_id": ..., "raw_text": ...} JSONL ...
import_answers("answers.jsonl", "run/dataset/blind", "claude-code-<model>", "run/results/file__cc__image")
```
Provider is recorded as `file`, `is_mock=False`; tasks without an answer are recorded as errors.

## Text-layer baseline

`export_text_layer_pack(dataset_dir, out_dir)` reads `tasks.jsonl` and `render_meta/<spec_id>.json` and writes
`out_dir/questions.jsonl` (BlindItem fields + `text_layer`, no images). Run with
`run_eval(out_dir, provider, model, ..., condition="text_layer")`, or keep the normal blind dir and pass
`text_layer_pack=out_dir`. The dump holds printed strings only (panels in grid order, tables as rows,
bars paired with categories); no coordinates, colours, ids or fault data. Data-dependent positions never
set the order, so heights/ranks cannot leak. Visual-only faults (legend swap, status colour, label vs
geometry) are invisible in it by construction.

## Integrity rule: mock is never a result

`mock` is a synthetic responder with a configurable accuracy profile. It is the only component that reads
hidden truth (it must, to simulate accuracy), sets `is_mock=True` on every response and is labelled
`[MOCK]`. `compute_metrics` lists mock runs under `mock_runs`, never under `runs`, and never merges runs
that differ in (provider, model, condition, is_mock). Do not put mock numbers in any report table, claim
or figure. `baseline:*` providers (`always_consistent`, `always_faulty_majority_class`, `uniform_random`) are
real no-model reference rows (`kind="baseline"`, `is_mock=False`).

## Scoring and metrics (definitions live in `scoring.py` / `metrics.py` docstrings)

* Audit: `score = 0.4 detection + 0.2 class + 0.3 widget + 0.1 element` over the components that apply
  (clean: detection only); `correct = detection AND (clean OR (class AND widget))`. Widget/element match
  is case, punctuation, quote and whitespace tolerant and accepts `widget_aliases`.
* Probes: NUMBER within `tolerance_abs` or `tolerance_rel`, COUNT exact, CHOICE/TEXT normalised value or
  `accepted`, BOOL. Scoring re-parses `raw_text` with the current parser.
* Error categories: false_alarm, missed_fault, wrong_class, wrong_widget, wrong_element (set on a correct
  audit with a wrong element), wrong_value, format_error (incl. a choice outside the options), empty
  (no text, including API failures).
* Unanswered responses are wrong everywhere (a missed fault on faulty audits, a false positive on clean
  ones). Sensitivity = faulty base flagged AND clean twin answered "consistent"; invariance = identical
  (consistent, fault type, widget) on base and restyled twin. Wilson 95% intervals on every accuracy.

Tests: `python3 -m pytest tests/eval -q` (offline, a few seconds).
