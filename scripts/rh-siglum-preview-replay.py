"""Install a verified preview into a separately built disposable acceptance tree."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

# Share the exact receipt inventory and limits with the producer.
spec = importlib.util.spec_from_file_location(
    "rh_siglum_receipt", Path(__file__).with_name("rh-siglum-preview-receipt.py"))
receipt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receipt)
REPLACE = {"static/latex/workbench.js", "static/latex/session.js"}
ADD = receipt.CORE - REPLACE - {"latex.html", "_headers"}
BASE_FILE = "rhmath-preview-base.json"
TESTED_FILE = "rhmath-verified-preview.json"
BASE_CORE = REPLACE | {"latex.html", "_headers", "toolbox/index.html", "toolbox/toolbox.js",
                       "static/latex/runtime-status.json", "static/latex/xzwasm.js"}


def baseline(root, run):
    assets = receipt.inventory(root, BASE_CORE)
    receipt.require(not (ADD & assets["files"].keys()), "baseline already contains candidate assets")
    return {"kind": "rhmath-preview-baseline-v1", "run": run, **assets}


def overlay_paths(base, tested):
    left, right = base["files"], tested["files"]
    receipt.require(not left.keys() - right.keys(), "candidate removed base assets")
    receipt.require(right.keys() - left.keys() == ADD, "candidate added unexpected assets")
    receipt.require({name for name in left if left[name] != right[name]} == REPLACE,
                    "candidate changed non-engine assets or omitted an engine edit")
    return sorted(ADD | REPLACE)


def read_record(root, name):
    receipt.require(stat.S_ISDIR(root.lstat().st_mode), "invalid artifact root")
    path = root / name
    receipt.file_identity(path, 2 * receipt.MIB)
    return json.loads(path.read_text(encoding="utf-8"))


def replay(bundle, clean, output, run):
    source = bundle / "matching-workbench"
    original = read_record(bundle, BASE_FILE)
    tested = receipt.verify_preview(source, read_record(bundle, TESTED_FILE), run)
    receipt.require(baseline(clean, run) == original, "independent build differs from tested baseline")
    changes = overlay_paths(original, tested)
    receipt.require(not output.exists() and not output.is_symlink(), "replay output must not exist")
    # All differences are determined before copying. Never mutate either input.
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="rh-replay-") as temp:
        tree = Path(temp) / "tree"
        shutil.copytree(clean, tree)
        for name in changes:
            dst = tree / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, dst)
        receipt.verify_preview(tree, tested, run)
        tree.rename(output)
    return len(changes), len(tested["files"])


def site_files(root):
    """Snapshot the full site, including paths outside the verified workbench."""
    receipt.require(stat.S_ISDIR(root.lstat().st_mode), "invalid site root")
    files = {}
    for parent, folders, names in os.walk(root, followlinks=False):
        for name in folders + names:
            path = Path(parent, name)
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            relative = path.relative_to(root).as_posix()
            receipt.require(stat.S_ISREG(info.st_mode), "invalid site asset: " + relative)
            receipt.require(not relative.endswith(("/icu-rebuilt.wasm", "/busytex.wasm")),
                            "raw compiler forbidden in the staged site")
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = path.lstat()
            receipt.require((info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                            == (after.st_dev, after.st_ino, after.st_mode, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                            "site asset changed while hashing: " + relative)
            files[relative] = {"bytes": info.st_size, "sha256": digest}
    return dict(sorted(files.items()))


def verify_site(root, expected):
    observed = site_files(root)
    drift = sorted(name for name in expected.keys() | observed.keys()
                   if expected.get(name) != observed.get(name))
    receipt.require(not drift, "staged site differs: " + ", ".join(drift[:8]))
    return len(observed)


def stage_site(replayed, clean, output, bundle, run):
    original = read_record(bundle, BASE_FILE)
    tested = receipt.verify_preview(replayed, read_record(bundle, TESTED_FILE), run)
    receipt.require(original.get("run") == run, "site baseline workflow identity mismatch")
    changes = overlay_paths(original, tested)
    clean_files = site_files(clean)
    receipt.require({"index.html", "_worker.js", "_routes.json", "open-math-release.json"}
                    <= clean_files.keys(), "expected complete site build")
    drift = sorted(name for name, identity in original["files"].items()
                   if clean_files.get(name) != identity)
    receipt.require(not drift, "site workbench baseline differs: " + ", ".join(drift[:8]))
    receipt.require(not (ADD & clean_files.keys()), "clean site already contains candidate assets")
    expected = {**clean_files, **tested["files"]}
    receipt.require(not output.exists() and not output.is_symlink(), "site output must not exist")
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="rh-site-") as tmp:
        tree = Path(tmp) / "site"
        shutil.copytree(clean, tree)
        for name in changes:
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(replayed / name, path)
        verify_site(tree, expected)
        tree.rename(output)
    return expected


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean, bundle, output = (root / s for s in ("base", "artifact", "output"))
        source = bundle / "matching-workbench"
        run = {"checkout": "a" * 40, "id": "11", "attempt": "1"}
        for name in BASE_CORE:
            p = clean / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(name)
        shutil.copytree(clean, source)
        for name in ADD | REPLACE:
            p = source / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("candidate: " + name)
        original = baseline(clean, run)
        receipt.write_json(bundle / BASE_FILE, original)
        for log, markers in receipt.STAGES.values():
            (bundle / log).write_text("\n".join(markers) + "\nPASS: real workbench used packed WASM only: {'packed': 8, 'raw': 0}\n")
        def reseal():
            (bundle / TESTED_FILE).unlink(missing_ok=True)
            receipt.write_json(bundle / TESTED_FILE, receipt.result(source, receipt.record_stamp(source, run), run))
        reseal()

        def reject(fn, message):
            try:
                fn()
            except ValueError as exc:
                receipt.require(message in str(exc), str(exc))
            else:
                raise AssertionError("expected rejection: " + message)
            receipt.require(not output.exists(), "failure left a replay output")

        reject(lambda: replay(bundle, clean, output, {**run, "attempt": "2"}), "receipt mismatch")
        page = clean / "toolbox/index.html"
        page.write_text("old build")
        reject(lambda: replay(bundle, clean, output, run), "independent build differs")
        page.write_text("toolbox/index.html")
        drift = source / "toolbox/index.html"
        drift.write_text("modified after test")
        reject(lambda: replay(bundle, clean, output, run), "receipt mismatch")
        reseal()
        reject(lambda: replay(bundle, clean, output, run), "changed non-engine assets")
        drift.write_text("toolbox/index.html")
        reseal()
        assert replay(bundle, clean, output, run) == (len(REPLACE | ADD), len(BASE_CORE | ADD))
        assert baseline(clean, run) == original
        assert receipt.inventory(source) == receipt.inventory(output)
        site = root / "dist-rh"
        site_output = root / "candidate-site"
        shutil.copytree(clean, site)
        for name in ("index.html", "_worker.js", "_routes.json", "open-math-release.json", "empty"):
            (site / name).touch()
        untouched = site / "_worker.js"
        untouched.write_bytes(b"normal site worker")
        (site / "static/latex/session.js").write_text("stale engine")
        try:
            stage_site(output, site, site_output, bundle, run)
        except ValueError as exc:
            receipt.require("site workbench baseline differs" in str(exc), str(exc))
        else:
            raise AssertionError("accepted the wrong full-site base")
        assert not site_output.exists()
        shutil.copyfile(clean / "static/latex/session.js", site / "static/latex/session.js")
        before = site_files(site)
        planned = stage_site(output, site, site_output, bundle, run)
        assert site_files(site) == before
        assert planned["_worker.js"] == before["_worker.js"]
        assert verify_site(site_output, planned) == len(before) + len(ADD)
        (site_output / "_worker.js").write_text("modified non-workbench asset")
        try:
            verify_site(site_output, planned)
        except ValueError as exc:
            receipt.require("_worker.js" in str(exc), str(exc))
        else:
            raise AssertionError("accepted site asset drift after testing")
    print("PASS verified preview replay: baseline, run identity, tamper, fixed engine delta and byte-exact output")


def main():
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return
    if len(sys.argv) != 2 or sys.argv[1] not in {"capture", "replay", "verify", "stage-site", "verify-site"}:
        raise SystemExit("expected capture, replay, verify, stage-site or verify-site")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    run = receipt.workflow_identity()
    if sys.argv[1] == "capture":
        receipt.write_json(temp / BASE_FILE, baseline(temp / "matching-workbench", run))
    elif sys.argv[1] == "replay":
        changes, files = replay(temp / "downloaded-preview", temp / "fresh-workbench",
                                temp / "replayed-workbench", run)
        print(f"Preview replay only: {changes} candidate assets, all {files} output files verified")
    elif sys.argv[1] == "verify":
        bundle = temp / "downloaded-preview"
        tested = receipt.verify_preview(temp / "replayed-workbench", read_record(bundle, TESTED_FILE), run)
        print("Replayed preview unchanged:", len(tested["files"]), "files")
    else:
        site = temp / "candidate-site"
        manifest = temp / "rhmath-candidate-site.json"
        if sys.argv[1] == "stage-site":
            files = stage_site(temp / "replayed-workbench", Path.cwd() / "dist-rh",
                               site, temp / "downloaded-preview", run)
            receipt.write_json(manifest, {"run": run, "releaseReady": False, "files": files})
            print(f"Full-site candidate only: {len(files)} files checked, {len(ADD | REPLACE)} updated")
        else:
            record = read_record(temp, manifest.name)
            receipt.require(record.get("run") == run and record.get("releaseReady") is False,
                            "site evidence belongs to another run or scope")
            print("Full-site candidate unchanged:", verify_site(site, record["files"]), "files")


if __name__ == "__main__":
    main()
