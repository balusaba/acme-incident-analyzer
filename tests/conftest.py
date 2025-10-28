"""
Ensure the repo root is on sys.path so 'import src...' works in any runner/CI.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # repo root (one level above tests/)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
