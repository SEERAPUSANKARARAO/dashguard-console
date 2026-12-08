"""DashGuard Bench report: ``build_report(run_dir)`` writes ``<run_dir>/report/index.html`` (+ report.md, figures/)."""
from dashguard.report.build import build_report
from dashguard.report.describe import describe_answer, describe_evidence, describe_question

__all__ = ["build_report", "describe_answer", "describe_evidence", "describe_question"]
