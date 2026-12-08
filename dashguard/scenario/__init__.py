"""dashguard.scenario: seeded generation of clean dashboard specs, restyle twins and invariants."""
from .generator import generate_spec, restyle
from .invariants import check_clean_invariants

__all__ = ["generate_spec", "restyle", "check_clean_invariants"]
