"""Resolve and verify the candidate's published Toolframe dependencies for CI."""

import argparse
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELECTOR = ROOT / "scripts/pypi_selection.py"


def resolve(directory, wheel, mode="latest"):
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    project = config["project"]
    requirements = [
        *config["dependency-groups"]["dev"],
        *(
            spec
            for extras in project.get("optional-dependencies", {}).values()
            for spec in extras
        ),
    ]
    if mode == "minimum":
        (sdk,) = [
            spec for spec in project["dependencies"] if spec.startswith("toolframe-sdk")
        ]
        (floor,) = re.findall(r">=\s*([^,;\s]+)", sdk)
        requirements.append(f"toolframe-sdk=={floor}")
    command = [
        sys.executable,
        SELECTOR,
        "resolve",
        "--output",
        directory,
        "--candidate-wheel",
        wheel,
    ]
    for spec in requirements:
        command.extend(("--requirement", spec))
    subprocess.run(command, check=True)


def constraints(directory, wheel, destination):
    subprocess.run(
        [
            sys.executable,
            SELECTOR,
            "verify",
            "--directory",
            directory,
            "--candidate-wheel",
            wheel,
            "--wheel-constraints",
            destination,
        ],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--mode", choices=("minimum", "latest"), required=True)
    parser.add_argument(
        "--resolve", action="store_true", help="Create a fresh PyPI selection"
    )
    parser.add_argument("--sdk-driver", required=True, type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.resolve:
        resolve(args.directory, args.wheel, args.mode)
    with tempfile.TemporaryDirectory() as temporary:
        selected = Path(temporary) / "wheels.txt"
        constraints(args.directory, args.wheel, selected)
        wheels = {}
        for line in selected.read_text().splitlines():
            name, uri = line.split(" @ ", 1)
            wheels[name] = Path.from_uri(uri)
    command = [
        "uv",
        "run",
        "--no-project",
        "--with",
        "packaging>=25",
        "python",
        args.sdk_driver,
        "--project",
        ROOT,
        "--mode",
        args.mode,
        "--wheel",
        args.wheel,
        "--sdk-wheel",
        wheels.pop("toolframe-sdk"),
        "--output",
        args.report,
    ]
    for path in wheels.values():
        command.extend(("--dependency-wheel", path))
    subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
