"""Make the project root importable so tests can `from backend import ...`.

Also load .env at collection time so @pytest.mark.skipif decorators that check
os.getenv("ANTHROPIC_API_KEY") see the value the same way the runtime does.
"""
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env", override=True)
