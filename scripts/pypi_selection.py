"""Run the shared Toolframe SDK CI resolver at its reviewed revision."""

import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

REVISION = "b609f6f0208e9b2b1e7d2e3c0765eeb93ea9d99b"
SHA256 = "700dcbf9e8cec5ab78c691b7d31735f8959a7cd7a3578909b2f6455c27026a3d"
URL = f"https://raw.githubusercontent.com/toolframe/toolframe-sdk/{REVISION}/scripts/pypi_selection.py"


def checked(source: Path) -> Path:
    if hashlib.sha256(source.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"Incorrect SHA-256 for the SDK CI resolver: {source}")
    return source


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--directory", type=Path)
    args, _ = parser.parse_known_args()
    if sys.argv[1:2] == ["verify"] and args.directory:
        source = checked(args.directory / "resolver.py")
    else:
        cache = Path(__file__).resolve().parents[1] / "build" / "ci-tools" / REVISION
        cache.mkdir(parents=True, exist_ok=True)
        source = cache / "pypi_selection.py"
        if not source.exists():
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                downloaded = Path(tmp) / source.name
                with urlopen(URL, timeout=60) as response:
                    downloaded.write_bytes(response.read())
                checked(downloaded).replace(source)
        checked(source)
    return subprocess.call([sys.executable, "-I", source, *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(main())
