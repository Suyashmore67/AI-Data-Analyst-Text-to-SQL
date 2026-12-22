"""Configure pytest — adds the project root to sys.path so `from core.xxx import ...` works."""
import sys
from pathlib import Path

# Insert the project root (where core/ and eval/ live) at the front of sys.path.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
