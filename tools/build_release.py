"""Build the ZIP that the app's "Update from ZIP" button accepts."""
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from priestbot.install_core import inspect_folder, inspect_zip  # noqa: E402

version, files = inspect_folder(ROOT)
out = Path(sys.argv[1] if len(sys.argv) > 1 else ".") / f"PriestBot-v{version}.zip"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for name in files:
        if not name.startswith("tests/"):
            z.write(ROOT / name, name)
inspect_zip(out)
print(out)
