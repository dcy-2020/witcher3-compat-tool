"""Build and smoke-test the standalone English desktop executable on Windows."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out.resolve()
    if os.name != "nt":
        raise SystemExit("Build this asset on Windows.")
    checks = out / "SHA256SUMS.txt"
    target = out / "W3Compat.exe"
    if not checks.is_file() or target.exists():
        raise SystemExit("Run build_release.py in a new output directory first.")
    with tempfile.TemporaryDirectory() as temp:
        subprocess.run([sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
                        "--name", "W3Compat", "--paths", str(ROOT), "--workpath", temp, "--specpath", temp,
                        "--distpath", str(out), "--log-level", "WARN",
                        "--add-data", str(ROOT / "w3compat/fingerprints.json") + ":w3compat",
                        "--add-data", str(ROOT / "LICENSE") + ":.", str(ROOT / "scripts/desktop.py")],
                       cwd=ROOT, check=True)
        subprocess.run([str(target), "--self-test"], timeout=120, cwd=temp, check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    with checks.open("a", encoding="ascii", newline="\n") as stream:
        stream.write(hashlib.sha256(target.read_bytes()).hexdigest() + "  " + target.name + "\n")
    print("Verified desktop executable:", target)


if __name__ == "__main__":
    main()
