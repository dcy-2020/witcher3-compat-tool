"""Build source ZIP and a dependency-free Python zipapp from an allowlist."""
import argparse
import hashlib
from pathlib import Path
import tempfile
import shutil
import zipapp
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def source_files():
    fixed = [".gitignore", "pyproject.toml", "LICENSE", "README.md", "README.zh-CN.md",
             "CHANGELOG.md", "CONTRIBUTING.md", ".github/workflows/tests.yml",
             ".github/workflows/release.yml", "scripts/build_release.py", "scripts/build_windows.py",
             "scripts/desktop.py", "w3compat/fingerprints.json"]
    modules = ["__init__", "__main__", "cli", "inventory", "migration", "paths", "rebase",
               "scan", "script", "transaction", "gui", "install", "profiles", "review",
               "automatic", "assets", "interface", "localization", "recovery", "selection"]
    fixed += [f"w3compat/{name}.py" for name in modules]
    fixed += [f"tests/test_{name}.py" for name in ("migration", "scan", "script", "transaction", "release", "automatic")]
    fixed += ["docs/MIGRATION.md", "docs/RULES.md", "docs/VALIDATION.md", "docs/MOD_NOTES.md", "docs/AUTO.md"]
    paths = [ROOT / name for name in fixed]
    for path in paths:
        if not path.is_file() or path.is_symlink():
            raise ValueError("Missing or linked release source: " + path.name)
    return paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    version = (ROOT / "w3compat/__init__.py").read_text("utf-8").split('__version__ = "', 1)[1].split('"', 1)[0]
    name = "witcher3-compat-tool-" + version
    args.out.mkdir(parents=True, exist_ok=True)
    source = args.out / (name + ".zip")
    app = args.out / (name + ".pyz")
    hashes = args.out / "SHA256SUMS.txt"
    if any(path.exists() for path in (source, app, hashes)):
        raise ValueError("Release outputs already exist; use a fresh output directory")
    files = source_files()
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, name + "/" + path.relative_to(ROOT).as_posix())
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        (directory / "w3compat").mkdir()
        for path in files:
            if path.parent == ROOT / "w3compat":
                shutil.copy2(path, directory / "w3compat" / path.name)
        shutil.copy2(ROOT / "LICENSE", directory / "LICENSE")
        # The automatically generated entry point discards the CLI exit code.
        (directory / "__main__.py").write_bytes(b"from w3compat.cli import main\nraise SystemExit(main())\n")
        zipapp.create_archive(directory, target=app, compressed=True)
    hashes.write_text("".join(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n" for path in (source, app)), encoding="utf-8", newline="\n")
    print(f"Source: {source}\nZipapp: {app}\nChecksums: {hashes}")


if __name__ == "__main__":
    main()
