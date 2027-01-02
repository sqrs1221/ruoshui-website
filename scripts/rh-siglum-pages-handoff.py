"""Verify transfer of the complete Pages rehearsal tree; never authorize deployment."""
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys

spec = importlib.util.spec_from_file_location("replay", Path(__file__).with_name("rh-siglum-preview-replay.py"))
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
receipt = replay.receipt

SITE = "candidate-site"
ORIGINAL = "rhmath-candidate-site.json"
HANDOFF = "rhmath-pages-handoff.json"
KIND = "rhmath-pages-handoff-not-release-v1"
MAX_FILES = 12000
MAX_TOTAL = 750 * receipt.MIB
MAX_FILE = 25 * receipt.MIB
REQUIRED = {"index.html", "_worker.js", "_routes.json", "_headers", "open-math-release.json",
            "latex.html", "toolbox/index.html", "toolbox/toolbox.js", "static/latex/icu-rebuilt.wasm.pack"}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        receipt.require(key not in result, "duplicate manifest key")
        result[key] = value
    return result


def read(root, name):
    path = root / name
    receipt.file_identity(path, 2 * receipt.MIB)
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def validate(record, run, sealed):
    keys = {"run", "releaseReady", "files"}
    receipt.require(isinstance(record, dict) and set(record) == (keys | {"kind"} if sealed else keys),
                    "unexpected Pages handoff fields")
    receipt.require(record["run"] == run and record["releaseReady"] is False and (
        not sealed or record["kind"] == KIND), "wrong Pages handoff identity or scope")
    files = record["files"]
    receipt.require(isinstance(files, dict) and REQUIRED <= files.keys() and len(files) <= MAX_FILES,
                    "invalid Pages handoff inventory")
    total = 0
    for name, identity in files.items():
        receipt.require(isinstance(name, str) and 0 < len(name.encode()) <= 1024 and
                        not re.search(r"[\\\x00-\x1f\x7f]", name) and
                        all(part not in ("", ".", "..") for part in name.split("/")),
                        "invalid Pages handoff path")
        receipt.require(isinstance(identity, dict) and set(identity) == {"bytes", "sha256"} and
                        type(identity["bytes"]) is int and 0 <= identity["bytes"] <= MAX_FILE and
                        isinstance(identity["sha256"], str) and re.fullmatch("[0-9a-f]{64}", identity["sha256"]),
                        "invalid Pages handoff file identity")
        total += identity["bytes"]
        receipt.require(total <= MAX_TOTAL, "Pages handoff exceeds total size budget")
    return files, total


def verify_tree(root, expected, expected_size):
    # Reject extra files and wrong lengths before hashing any receiving-side file.
    receipt.require(stat.S_ISDIR(root.lstat().st_mode), "invalid Pages tree root")
    seen = set()
    total = 0
    entries = 0
    for parent, folders, names in os.walk(root, followlinks=False):
        for name in folders + names:
            entries += 1
            receipt.require(entries <= MAX_FILES * 4, "Pages tree exceeds entry budget")
            path = Path(parent) / name
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            relative = path.relative_to(root).as_posix()
            receipt.require(stat.S_ISREG(info.st_mode) and relative in expected,
                            "unexpected Pages file: " + relative)
            receipt.require(info.st_size == expected[relative]["bytes"],
                            "wrong Pages file size: " + relative)
            total += info.st_size
            receipt.require(total <= expected_size, "Pages tree exceeds expected size")
            seen.add(relative)
    receipt.require(seen == expected.keys() and total == expected_size, "incomplete Pages handoff")
    return replay.verify_site(root, expected)


def seal(temp, run):
    original = read(temp, ORIGINAL)
    files, size = validate(original, run, sealed=False)
    count = verify_tree(temp / SITE, files, size)
    handoff = temp / HANDOFF
    receipt.write_json(handoff, {**original, "kind": KIND})
    receipt.file_identity(handoff, 2 * receipt.MIB)
    return count, size


def verified_pages(root, run):
    receipt.require(stat.S_ISDIR(root.lstat().st_mode), "invalid handoff root")
    receipt.require({p.name for p in root.iterdir()} == {HANDOFF, SITE}, "unexpected handoff layout")
    files, size = validate(read(root, HANDOFF), run, sealed=True)
    return files, verify_tree(root / SITE, files, size), size


def verify(root, run):
    _, count, size = verified_pages(root, run)
    return count, size


def verify_pair(preview_root, pages_root, run):
    """Join the independently completed formal and Pages checks, with no release claim."""
    receipt.require(stat.S_ISDIR(preview_root.lstat().st_mode), "invalid preview handoff root")
    receipt.require({p.name for p in preview_root.iterdir()} ==
                    {"matching-workbench", replay.BASE_FILE, replay.TESTED_FILE},
                    "unexpected preview handoff layout")
    preview = receipt.verify_preview(preview_root / "matching-workbench",
                                     read(preview_root, replay.TESTED_FILE), run)
    files, count, total = verified_pages(pages_root, run)
    drift = sorted(name for name, identity in preview["files"].items()
                   if files.get(name) != identity)
    receipt.require(not drift, "formal workbench differs from Pages handoff: " + ", ".join(drift[:8]))
    return len(preview["files"]), count, total


if __name__ == "__main__":
    args = sys.argv[1:]
    run = receipt.workflow_identity()
    if args == ["seal"]:
        count, total = seal(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True), run)
    elif len(args) == 2 and args[0] == "verify":
        count, total = verify(Path(args[1]), run)
    elif len(args) == 3 and args[0] == "verify-pair":
        overlap, count, total = verify_pair(Path(args[1]), Path(args[2]), run)
        print(f"Formal workbench / Pages overlap (not release): {overlap} matching files")
    else:
        raise SystemExit("expected seal, verify ARTIFACT_ROOT or verify-pair PREVIEW_ROOT PAGES_ROOT")
    print(f"Pages handoff (not release): {count} files, {total} bytes verified")
