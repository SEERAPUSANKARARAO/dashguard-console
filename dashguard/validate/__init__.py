"""DashGuard validation: independent re-derivation of reference answers (see README.md).

Public API: ``validate_task``, ``run_mutation_suite``, ``build_review_sheet``, ``summarize_reports``;
helpers ``load_items`` / ``validate_dataset`` / ``audit_blind_pack`` / ``blind_leaks``.
"""
from .checks import blind_leaks, validate_task
from .dataset import audit_blind_pack, load_items, validate_dataset
from .mutate import run_mutation_suite
from .review import build_review_sheet, reference_answer
from .summary import summarize_reports

__all__ = ["validate_task", "run_mutation_suite", "build_review_sheet", "summarize_reports", "reference_answer",
           "load_items", "validate_dataset", "audit_blind_pack", "blind_leaks"]
