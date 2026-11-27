# Tests run from source without installing, as for the other pipelines (pytest.ini pythonpath provides water_core).
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
