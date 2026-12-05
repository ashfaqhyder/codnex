"""Rebuild the two review inputs from readable sources."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parent / "examples"
for revision in ("baseline", "revised"):
    with ZipFile(root / f"{revision}.zip", "w", ZIP_DEFLATED) as archive:
        for path in sorted((root / "course").rglob("*")):
            if path.is_file():
                source = path.read_text(encoding="utf-8")
                if revision == "revised":
                    source = source.replace("a == b", "a === b").replace("if (x < 0);", "if (x < 0) return 0;")
                    if path.name == "double.py":
                        source = "import os\n\n" + source
                archive.writestr(path.relative_to(root / "course").as_posix(), source)
