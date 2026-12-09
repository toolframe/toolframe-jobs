"""Validate publishable artifacts and their installed behavior in fresh environments."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

from plugin_ci import constraints, resolve

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "3.14.7"

INSTALLED_CHECK = """
import importlib, importlib.metadata as m, json, pathlib, sys
name, version, artifact, expected_plugins = sys.argv[1:]
assert m.version(name) == version
distribution = m.distribution(name)
direct = json.loads(distribution.read_text('direct_url.json') or '{}')
assert pathlib.Path.from_uri(direct['url']).samefile(artifact)
module = importlib.import_module(name.replace('-', '_'))
location = pathlib.Path(module.__file__).resolve()
assert location.is_relative_to(pathlib.Path(sys.prefix).resolve())
plugins = distribution.entry_points.select(group="toolframe.plugins")
assert {entry.name: entry.value for entry in plugins} == json.loads(expected_plugins)
for entry in plugins:
    entry.load()
print(json.dumps({'name': name, 'version': version, 'module': str(location),
                  'entry_points': len(distribution.entry_points)}))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--output", type=Path, help="Build and validate the release in this directory"
    )
    mode.add_argument(
        "--check-wheel",
        type=Path,
        metavar="DIST",
        help="Test the wheel from a prior build",
    )
    parser.add_argument("--wheelhouse", action="append", type=Path, default=[])
    parser.add_argument(
        "--selection",
        type=Path,
        help="Write or reuse the dependency selection in this directory",
    )
    parser.add_argument(
        "--skip-lint",
        action="store_true",
        help="Use the separate CI code-quality check",
    )
    parser.add_argument("--release-ref", default="")
    args = parser.parse_args()
    if args.wheelhouse and args.selection:
        parser.error("--wheelhouse and --selection select different dependency sources")
    document = tomllib.loads((ROOT / "pyproject.toml").read_text())
    project = document["project"]
    if args.release_ref and args.release_ref != f"refs/tags/v{project['version']}":
        parser.error(f"Release requires refs/tags/v{project['version']}")
    links = [
        part
        for path in args.wheelhouse
        for part in ("--find-links", str(path.resolve()))
    ]
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}
    }
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    with tempfile.TemporaryDirectory(prefix=f"{project['name']}-release-") as temporary:
        work = Path(temporary)

        def run(*command, cwd=ROOT):
            command = list(map(str, command))
            print("+ " + " ".join(command), flush=True)
            subprocess.run(command, cwd=cwd, env=env, check=True)

        def select_dependencies(wheel, distribution_directory):
            if args.wheelhouse:
                return
            directory = args.selection or distribution_directory.with_name(
                distribution_directory.name + "-selection"
            )
            if args.check_wheel is None:
                resolve(directory, wheel)
            elif args.selection is None and not directory.exists():
                directory = work / "selection"
                resolve(directory, wheel)
            selected = work / "selected-wheels.txt"
            constraints(directory, wheel, selected)
            env["UV_CONSTRAINT"] = str(selected)

        def environment(name):
            path = work / name
            run("uv", "venv", "--python", PYTHON, path)
            return path / "bin/python"

        def check_consumer(name, artifact):
            python = environment(name)
            run(
                "uv",
                "pip",
                "install",
                "--python",
                python,
                "--no-sources",
                *links,
                artifact,
            )
            run("uv", "pip", "check", "--python", python)
            run(
                python,
                "-I",
                "-c",
                INSTALLED_CHECK,
                project["name"],
                project["version"],
                artifact,
                json.dumps(
                    project.get("entry-points", {}).get("toolframe.plugins", {})
                ),
                cwd=work,
            )
            return python

        if args.check_wheel is not None:
            wheels = list(args.check_wheel.resolve().glob("*.whl"))
            if len(wheels) != 1:
                parser.error(
                    "--check-wheel requires a directory containing exactly one wheel"
                )
            select_dependencies(wheels[0], args.check_wheel.resolve())
            wheel = wheels[0]
            python = check_consumer("wheel-consumer", wheel)
            run(
                "uv",
                "pip",
                "install",
                "--python",
                python,
                "--no-sources",
                *links,
                "--group",
                "dev",
            )
            run(
                python,
                "-I",
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "tests/test_plugin.py::test_installed_worker_describes_its_resources_and_exits_on_eof",
                "tests/test_runner.py",
                "tests/test_verification_workspace.py",
                "tests/test_verifier_lifecycle.py",
            )
            return

        output = args.output.resolve()
        if output.exists() and any(output.iterdir()):
            parser.error("--output must be absent or empty")
        dist = work / "dist"
        run("uv", "build", "--no-sources", "--python", PYTHON, "--out-dir", dist, ROOT)
        (wheel,) = dist.glob("*.whl")
        (sdist,) = dist.glob("*.tar.gz")
        select_dependencies(wheel, output)
        with zipfile.ZipFile(wheel) as bundle:
            names = bundle.namelist()
            metadata = BytesParser().parsebytes(
                bundle.read(next(n for n in names if n.endswith(".dist-info/METADATA")))
            )
            assert metadata["Name"] == project["name"]
            assert metadata["Version"] == project["version"]
            assert metadata["License-Expression"] == project["license"]
            assert "byfb" in metadata["Author-email"]
            assert len(metadata.get_all("Project-URL", [])) >= 3
            for name in project["license-files"]:
                assert (
                    bundle.read(
                        next(n for n in names if n.endswith("/licenses/" + name))
                    )
                    == (ROOT / name).read_bytes()
                )
        with tarfile.open(sdist) as bundle:
            source_names = bundle.getnames()
        forbidden = {".git", ".local", ".issues", ".worktrees", ".venv", "__pycache__"}
        assert not any(
            forbidden.intersection(Path(name).parts) for name in names + source_names
        )
        run(
            "uv",
            "tool",
            "run",
            "--python",
            PYTHON,
            "--from",
            "twine==7.0.0",
            "twine",
            "check",
            "--strict",
            wheel,
            sdist,
        )

        extras = sorted(project.get("optional-dependencies", {}))
        requirement = str(wheel) + ("[" + ",".join(extras) + "]" if extras else "")
        groups = document.get("dependency-groups", {})
        development = [*groups.get("dev", []), *groups.get("integration", [])]
        assert all(isinstance(item, str) for item in development)
        python = environment("tests")
        run(
            "uv",
            "pip",
            "install",
            "--python",
            python,
            "--no-sources",
            *links,
            requirement,
            *development,
        )
        run("uv", "pip", "check", "--python", python)
        if not args.skip_lint:
            run(python, "-I", "-m", "ruff", "check", "src", "tests", "scripts")
        run(
            python,
            "-I",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
        )

        for name, artifact in (("wheel-consumer", wheel), ("sdist-consumer", sdist)):
            check_consumer(name, artifact)
        output.mkdir(parents=True, exist_ok=True)
        for artifact in (wheel, sdist):
            shutil.copy2(artifact, output / artifact.name)
        hashes = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (wheel, sdist)
        }
        if github_output := os.environ.get("GITHUB_OUTPUT"):
            with Path(github_output).open("a", encoding="utf-8") as stream:
                print("distribution-sha256=" + json.dumps(hashes), file=stream)
        print(
            json.dumps(
                {
                    "package": project["name"],
                    "version": project["version"],
                    "passed": True,
                    "sha256": hashes,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
