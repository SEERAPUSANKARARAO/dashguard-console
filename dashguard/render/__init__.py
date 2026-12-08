"""DashGuard renderer: DashboardSpec -> deterministic PNG + RenderMeta (see README.md)."""
from dashguard.render.core import render_dashboard
from dashguard.render.palette import COLOR_NAMES, STATUS_COLOR_NAMES, THEMES, color_name

__all__ = ["render_dashboard", "COLOR_NAMES", "STATUS_COLOR_NAMES", "THEMES", "color_name"]
