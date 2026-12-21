#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/../bkflow/apigw/docs"
# Build a complete, reproducible archive before replacing the previous one.
python_bin=python3
if ! command -v "$python_bin" >/dev/null 2>&1; then
    python_bin=python
fi
"$python_bin" - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

target = Path("apigw-docs.zip")
with TemporaryDirectory(dir=".") as directory:
    archive = Path(directory) / target.name
    with ZipFile(archive, "w") as output:
        for language in ("zh", "en"):
            files = sorted(Path(language).rglob("*.md"))
            if not files:
                raise RuntimeError(f"No API documents for {language}")
            for path in files:
                info = ZipInfo(path.as_posix())
                info.external_attr = 0o100644 << 16
                output.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED)
    archive.replace(target)
PY
