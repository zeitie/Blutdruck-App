import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.excel_io import write_template

if __name__ == "__main__":
    target = Path(__file__).resolve().parent.parent / "downloads" / "blutdruck-vorlage.xlsx"
    target.parent.mkdir(parents=True, exist_ok=True)
    write_template(target)
    print(target)
