"""Preserve the exact browser-tested candidate; never a production authorization."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

MIB = 1024 * 1024
MAX_TOTAL = 192 * MIB
MAX_FILES = 2048
CORE = {
    "latex.html", "_headers", "static/latex/workbench.js", "static/latex/session.js",
    "static/latex/rh-siglum-packed-wasm.mjs", "static/latex/worker-matching.js",
    "static/latex/icu-rebuilt.wasm.pack", "static/latex/icu-rebuilt.js",
    "static/latex/icudt78l.dat", "static/latex/icu-matching/xelatex.fmt",
    "static/latex/icu-matching/pdflatex.fmt", "static/latex/matched-fandol/COPYING",
    "static/latex/matched-fandol/README", "static/latex/matched-fandol/SOURCE.txt",
} | {"static/latex/matched-fandol/Fandol" + name + ".otf" for name in (
    "Song-Regular", "Song-Bold", "Hei-Regular", "Hei-Bold", "Kai-Regular", "Fang-Regular"
)}
STAGES = {
    "smoke": ("rhmath-matching-workbench.log", (
        "PASS shared-pdf-cold", "PASS shared-xe-cold", "PASS isolated-pdf-cold",
        "PASS isolated-xe-cold", "PASS shared-pdf-to-xe", "PASS shared-xe-to-pdf",
    )),
    "project": ("rhmath-matching-project.log", (
        "RHMath real-browser pdfLaTeX, XeLaTeX, Chinese project, mobile pagination, persistence, ZIP and error acceptance passed.",
        "PASS real XDV source line ",
    )),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def file_identity(path, maximum=25 * MIB):
    entry = path.lstat()
    require(stat.S_ISREG(entry.st_mode) and 0 < entry.st_size <= maximum, "invalid preview file: " + path.name)
    digest = hashlib.sha256()
    length = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(512 * 1024), b""):
            length += len(chunk)
            require(length <= maximum, "file grew during preview read")
            digest.update(chunk)
    require(length == entry.st_size, "preview file changed during read")
    return {"bytes": length, "sha256": digest.hexdigest()}


def inventory(root, required=CORE):
    require(stat.S_ISDIR(root.lstat().st_mode), "invalid preview directory")
    assets = {}
    total = 0
    for parent, folders, files in os.walk(root, followlinks=False):
        for name in sorted(folders + files):
            path = Path(parent, name)
            name = path.relative_to(root).as_posix()
            entry = path.lstat()
            require(not any(part.startswith(".") for part in Path(name).parts)
                    and re.fullmatch(r"[A-Za-z0-9_./@+ -]+", name),
                    "invalid preview asset path: " + name)
            if stat.S_ISDIR(entry.st_mode):
                continue
            require(not name.endswith(("/busytex.wasm", "/icu-rebuilt.wasm")), "raw compiler forbidden")
            meta = file_identity(path)
            total += meta["bytes"]
            assets[name] = meta
            require(total <= MAX_TOTAL and len(assets) <= MAX_FILES, "preview inventory exceeds bounds")
    require(required <= assets.keys(), "missing candidate asset(s): " + ", ".join(sorted(required - assets.keys())))
    return {"files": dict(sorted(assets.items())), "bytes": total}


def record_stamp(root, run):
    return {"kind": "rhmath-tested-preview-input-v1", "run": run, **inventory(root)}


def result(root, stamp, run):
    require(stamp == record_stamp(root, run), "candidate test inputs changed")
    tests = {}
    for name, (file, markers) in STAGES.items():
        log = root.parent / file
        identity = file_identity(log, 8 * MIB)
        contents = log.read_text(encoding="utf-8")
        lines = contents.splitlines()
        require(all(any(line == marker or (marker.endswith(" ") and line.startswith(marker))
                        for line in lines) for marker in markers)
                and re.search(r"^PASS: real workbench used packed WASM only: \{'packed': [1-9][0-9]*, 'raw': 0\}$",
                              contents, flags=re.MULTILINE), "missing completed browser evidence: " + name)
        tests[name] = identity
    return {**stamp, "kind": "rhmath-verified-preview-v1", "scope": "browser-verified preview only",
            "releaseReady": False, "tests": tests}


def verify_preview(root, receipt, run):
    expected = record_stamp(root, run)
    expected.update(kind="rhmath-verified-preview-v1", scope="browser-verified preview only",
                    releaseReady=False)
    evidence = receipt.get("tests")
    require(isinstance(evidence, dict) and evidence.keys() == STAGES.keys()
            and all(isinstance(meta, dict) and meta.keys() == {"bytes", "sha256"}
                    and type(meta["bytes"]) is int and 0 < meta["bytes"] <= 8 * MIB
                    and isinstance(meta["sha256"], str)
                    and re.fullmatch(r"[a-f0-9]{64}", meta["sha256"]) for meta in evidence.values()),
            "invalid browser evidence identities")
    require({**expected, "tests": evidence} == receipt, "preview receipt mismatch")
    return receipt


def write_json(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, sort_keys=True, indent=2)
        stream.write("\n")


def self_test():
    def reject(fn, fragment):
        try:
            fn()
        except ValueError as error:
            require(fragment in str(error), str(error))
        else:
            raise AssertionError("unexpectedly accepted: " + fragment)

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "matching-workbench"
        for name in CORE:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        run = {"checkout": "a" * 40, "id": "1", "attempt": "1"}
        stamp = record_stamp(root, run)
        reject(lambda: result(root, stamp, {**run, "attempt": "2"}), "changed")
        path = root / "latex.html"
        path.write_text("latex.htmL")
        reject(lambda: result(root, stamp, run), "changed")
        path.write_text("latex.html")
        extra = root / "extra.js"
        extra.write_text("drift")
        reject(lambda: result(root, stamp, run), "changed")
        extra.unlink()
        extra.symlink_to(path)
        reject(lambda: record_stamp(root, run), "invalid preview file")
        extra.unlink()
        with extra.open("wb") as out:
            out.truncate(25 * MIB + 1)
        reject(lambda: record_stamp(root, run), "invalid preview file")
        extra.unlink()
        raw = root / "static/latex/icu-rebuilt.wasm"
        raw.write_bytes(b"bad")
        reject(lambda: record_stamp(root, run), "raw compiler")
        raw.unlink()
        for file, markers in STAGES.values():
            (root.parent / file).write_text("\n".join(markers) + "\nPASS: real workbench used packed WASM only: {'packed': 8, 'raw': 0}\n")
        smoke = root.parent / STAGES["smoke"][0]
        passed = smoke.read_text()
        smoke.write_text(passed.replace("'raw': 0", "'raw': 1"))
        reject(lambda: result(root, stamp, run), "missing completed browser evidence")
        smoke.write_text(passed)
        receipt = result(root, stamp, run)
        verify_preview(root, receipt, run)
        reject(lambda: verify_preview(root, {**receipt, "releaseReady": True}, run), "mismatch")
        reject(lambda: verify_preview(root, receipt, {**run, "id": "2"}), "mismatch")
        path.unlink()
        reject(lambda: record_stamp(root, run), "missing candidate asset")
    print("PASS preview receipt: exact stage inputs, drift, cross-attempt, symlink, raw WASM, browser evidence and non-release scope")


def workflow_identity():
    run = dict(zip(("checkout", "id", "attempt"), (os.environ[k] for k in (
        "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"
    ))))
    require(re.fullmatch(r"[a-f0-9]{40}", run["checkout"])
            and all(re.fullmatch(r"[1-9][0-9]{0,19}", run[k]) for k in ("id", "attempt")), "invalid workflow identity")
    return run


def main():
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return
    if len(sys.argv) != 2 or sys.argv[1] not in {"snapshot", "seal", "verify"}:
        raise SystemExit("expected snapshot, seal or verify")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    run = workflow_identity()
    root = temp / "matching-workbench"
    stamp_file = temp / "rhmath-preview-input.json"
    if sys.argv[1] == "snapshot":
        data = record_stamp(root, run)
        write_json(stamp_file, data)
    elif sys.argv[1] == "seal":
        file_identity(stamp_file, 2 * MIB)
        data = result(root, json.loads(stamp_file.read_text(encoding="utf-8")), run)
        write_json(temp / "rhmath-verified-preview.json", data)
    else:
        receipt_file = temp / "rhmath-verified-preview.json"
        file_identity(receipt_file, 2 * MIB)
        data = verify_preview(root, json.loads(receipt_file.read_text(encoding="utf-8")), run)
    print("Candidate preview only:", len(data["files"]), "files,", data["bytes"], "bytes")


if __name__ == "__main__":
    main()
