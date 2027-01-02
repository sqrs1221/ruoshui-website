"""Apply the complete formal SDK differential to the exact same-run candidate."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from rhmath_matched_sdk_transport import PACK_PATH, packed_identity

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("replay", SCRIPTS / "rh-siglum-preview-replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
receipt = replay.receipt
STATIC = "static/latex/"
FIXED = {PACK_PATH[1:], *(STATIC + name for name in (
    "rh-siglum-packed-wasm.mjs", "worker-matching.js", "icu-rebuilt.js", "icudt78l.dat",
    "xzwasm.js", "xzwasm.wasm", "icu-matching/pdflatex.fmt", "icu-matching/xelatex.fmt",
))}


def probe(site, record, scratch):
    for name in FIXED:
        receipt.require(receipt.file_identity(site / name) == record["files"][name],
                        "SDK input differs from sealed candidate: " + name)
    pack = PACK_PATH[1:]
    profile = packed_identity((site / pack).read_bytes(), record["files"][pack])
    manifest = scratch / "profile.json"
    manifest.write_text(json.dumps(profile))
    subprocess.run(["node", str(SCRIPTS / "test-rh-latex-sdk-probe.mjs"),
                    str(scratch), str(manifest)], check=True, timeout=60)
    env = dict(os.environ, RHMATH_LATEX_DIST=str(site), RHMATH_MATCHED_SDK_SCRATCH=str(scratch))
    subprocess.run([sys.executable, "-B", "-u", str(SCRIPTS / "test-rh-latex-sdk-probe.py")],
                   check=True, env=env, timeout=3600)


if __name__ == "__main__":
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    site = Path(os.environ.get("RHMATH_LATEX_DIST", str(temp / "candidate-site"))).resolve(strict=True)
    archive = temp / "downloaded-preview"
    sealed = receipt.verify_preview(archive / "matching-workbench", replay.read_record(archive, replay.TESTED_FILE),
                                    receipt.workflow_identity())
    with tempfile.TemporaryDirectory(prefix="rh-sdk-test-", dir=temp) as scratch:
        probe(site, sealed, Path(scratch))
