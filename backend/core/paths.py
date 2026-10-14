"""Stable resource locations shared by API, workers and administrator CLIs."""
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
PROMPTS_ROOT = BACKEND_ROOT / "prompts"
RUBRICS_ROOT = BACKEND_ROOT / "rubrics"
