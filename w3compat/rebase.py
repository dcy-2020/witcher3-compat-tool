"""Offline three-way preview. Only exact reverse merges become exportable candidates."""
from collections import Counter
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .script import ScriptError, analyze, decode, pair_delimiters, tokenize

MARKERS = re.compile(r"(?m)^[ \t]*(?:<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)")
DECL = re.compile(r"(?im)\b(?:function|event)\s+(\w+)\s*\(([^()]*)\)\s*(?::\s*([\w<>, \t]+))?")
MASK = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""", re.S)


def declarations(text):
    """Heuristic signature index; no class resolution. Ignore comments and literals."""
    result = {}
    for name, args, result_type in DECL.findall(MASK.sub(" ", text)):
        signature = re.sub(r"\s+", "", args + ":" + result_type).casefold()
        result.setdefault(name.casefold(), set()).add(signature)
    return result


def normal(text):
    if "\0" in text or MARKERS.search(text):
        raise ScriptError("Binary content or unresolved conflict markers")
    return "\n".join(line.rstrip(" \t") for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).rstrip("\n") + "\n"


def git_executable():
    # Do not take an executable from a game/mod directory via the Windows current-directory search.
    search = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    if os.name == "nt":
        for folder in search.split(os.pathsep):
            path = Path(folder) / "git.exe"
            if path.is_file():
                return str(path)
        return None
    return shutil.which("git", path=search)


def _merge(git, ours, base, new, directory):
    files = [directory / leaf for leaf in ("mod.txt", "base.txt", "target.txt")]
    for p, text in zip(files, (ours, base, new)):
        p.write_bytes(text.encode("utf-8"))
    command = [git, "merge-file", "-p", "--diff3", "-L", "MOD", "-L", "OLD", "-L", "TARGET",
               *(str(f) for f in files)]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CEILING_DIRECTORIES=str(directory.parent))
    try:
        result = subprocess.run(command, cwd=directory, env=env, capture_output=True, timeout=30,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as error:
        raise ScriptError("Git merge-file timed out") from error
    if not 0 <= result.returncode <= 127:
        raise ScriptError("Git merge-file failed")
    text = result.stdout.decode("utf-8").replace("\r\n", "\n")
    conflicts = text.count("<<<<<<< MOD\n")
    if min(127, conflicts) != result.returncode:
        raise ScriptError("Unexpected Git merge-file output")
    return text, conflicts


def _encode(original, before, after):
    """Restore source bytes on surviving lines. New lines use the dominant existing EOL."""
    import difflib
    source, encoding, bom = decode(original)
    endings = Counter(re.findall(r"\r\n|\r|\n", source))
    eol = endings.most_common(1)[0][0] if endings else "\n"
    raw = re.split(r"(?<=\n)|(?<=\r)(?!\n)", source)
    old = before.split("\n")[:-1]
    new = after.split("\n")[:-1]
    output = [s + eol for s in new]
    # No quadratic diff on large scripts using the common uniform format.
    if source != before.replace("\n", eol):
        for a, b, size in difflib.SequenceMatcher(None, old, new).get_matching_blocks():
            for i in range(size):
                prev = raw[a + i]
                output[b + i] = prev if prev.endswith(("\r", "\n")) else prev + eol
    text = "".join(output).rstrip("\r\n")
    trailing = re.search(r"[\r\n]+\Z", source)
    if trailing:
        text += trailing[0]
    if normal(text) != after:
        raise ScriptError("Output encoding roundtrip failed")
    return bom + text.encode(encoding)


def _portable_merge(ours, base, target):
    """Conservative fallback for PCs without Git. Even adjacent edits require review."""
    import difflib
    old = base.splitlines(True)
    edits = []
    for side, text in enumerate((ours, target)):
        new = text.splitlines(True)
        for kind, start, stop, a, b in difflib.SequenceMatcher(None, old, new).get_opcodes():
            if kind != "equal":
                edits.append((start, stop, side, new[a:b]))
    output, last, previous = [], 0, None
    for a, b, side, replacement in sorted(edits):
        if previous is not None and a <= last and side != previous:
            return "<<<<<<< MOD\n" + ours + "||||||| OLD\n" + base + "=======\n" + target + ">>>>>>> TARGET\n", 1
        output += old[last:a] + replacement
        last, previous = b, side
    return "".join(output + old[last:]), 0


def plan_script(original, base, target, git):
    """Return metadata, optional candidate bytes and optional conflict text."""
    before = normal(decode(original)[0])
    old = normal(decode(base)[0])
    new = normal(decode(target)[0])
    if before == new:
        return {"status": "matches_target"}, None, None
    if old == new:
        return {"status": "unchanged_native"}, None, None
    # Apply the same, scoped language transition to both inputs. Never rename new engine APIs.
    ours, ancestor = before, old
    edits = []
    if re.search(r"\b(?:map|set)\b", before) or re.search(r"\b(?:map|set)\b", old):
        left, edits, warnings = analyze(original)
        right, _, other = analyze(base)
        if warnings or other:
            return {"status": "manual", "reason": "ambiguous_identifier"}, None, None
        ours, ancestor = normal(decode(left)[0]), normal(decode(right)[0])
    # An override may be from a different release than the selected game.
    # A near-empty common ancestor makes even a clean merge misleading.
    before_lines = {line.strip() for line in ours.splitlines() if len(line.strip()) > 3}
    base_lines = {line.strip() for line in ancestor.splitlines() if len(line.strip()) > 3}
    if before_lines and base_lines and not (before_lines & base_lines) and ours != ancestor:
        return {"status": "manual", "reason": "no_common_source_lines"}, None, None
    with TemporaryDirectory(prefix="w3compat-merge-") as directory:
        def merge(left, center, right):
            if git:
                return _merge(git, left, center, right, Path(directory))
            return _portable_merge(left, center, right)
        merged, count = merge(ours, ancestor, new)
        if count:
            return {"status": "conflict", "blocks": count}, None, merged
        if merged == ours and not edits:
            return {"status": "manual", "reason": "already_integrated_or_wrong_base"}, None, None
        back, conflict = merge(merged, new, ancestor)
    if conflict or back != ours:
        return {"status": "manual", "reason": "reverse_merge_mismatch"}, None, None
    if Counter(ours.splitlines()) + Counter(new.splitlines()) != Counter(merged.splitlines()) + Counter(ancestor.splitlines()):
        return {"status": "manual", "reason": "line_delta_mismatch"}, None, None
    if MARKERS.search(merged):
        return {"status": "manual", "reason": "unexpected_markers"}, None, None
    a, b, c = (declarations(x) for x in (ancestor, new, merged))
    if any(not (sigs - a.get(key, set())) <= c.get(key, set()) for key, sigs in b.items()):
        return {"status": "manual", "reason": "missing_target_signature"}, None, None
    pair_delimiters(tokenize(merged))
    candidate = _encode(original, before, merged)
    if candidate == original:
        return {"status": "manual", "reason": "no_effective_delta"}, None, None
    return {"status": "candidate", "reverse_verified": True, "identifier_edits": len(edits)}, candidate, None
