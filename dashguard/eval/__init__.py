"""dashguard.eval: run frontier models on a blind task pack, score deterministically, aggregate.

Public API (see README.md):
    PROMPT_VERSION, build_prompt, prompt_sha256
    parse_answer
    get_provider, Provider
    run_eval, export_text_layer_pack, export_prompt_pack, import_answers
    score_responses, score_response
    compute_metrics

Mock results (``is_mock=True``) are synthetic and never merged with real model results.
"""
from dashguard.eval.metrics import compute_metrics, wilson_interval
from dashguard.eval.parsing import parse_answer
from dashguard.eval.prompts import PROMPT_VERSION, build_prompt, prompt_sha256
from dashguard.eval.providers import Provider, ProviderConfigError, ProviderError, get_provider
from dashguard.eval.runner import (
    export_prompt_pack,
    export_text_layer_pack,
    import_answers,
    run_dir_name,
    run_eval,
)
from dashguard.eval.scoring import score_response, score_responses

__all__ = [
    "PROMPT_VERSION", "build_prompt", "prompt_sha256", "parse_answer",
    "Provider", "ProviderError", "ProviderConfigError", "get_provider",
    "run_eval", "export_text_layer_pack", "export_prompt_pack", "import_answers", "run_dir_name",
    "score_responses", "score_response", "compute_metrics", "wilson_interval",
]
