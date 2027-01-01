"""CI-only SDK probes with exact replayed assets; never a production authorization."""
from collections import Counter
from functools import partial
import gzip
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("replay", SCRIPTS / "rh-siglum-preview-replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)
receipt = replay.receipt
STATIC = "/static/latex/"
PACK = STATIC + "icu-rebuilt.wasm.pack"
DIAGNOSTICS = {"/sdk-probe.html": "sdk-probe.html", STATIC + "sdk-probe.js": "static/latex/sdk-probe.js"}
CASES = {
    "pdf-default": "pdflatex", "xe-default": "xelatex",
    "xe-filename": "xelatex", "xe-family": "xelatex",
    "xe-eager-default": "xelatex", "xe-eager-filename": "xelatex",
}
FIXED = {PACK, STATIC + "rh-siglum-packed-wasm.mjs", STATIC + "worker-matching.js",
         STATIC + "icu-rebuilt.js", STATIC + "icudt78l.dat", STATIC + "xzwasm.js", STATIC + "xzwasm.wasm"}


def probe(site, record, scratch):
    for path in FIXED | {STATIC + "icu-matching/" + engine + ".fmt" for engine in set(CASES.values())}:
        name = path.removeprefix("/")
        receipt.require(receipt.file_identity(site / name) == record["files"][name],
                        "SDK probe input differs from sealed candidate: " + name)
    with gzip.open(site / PACK.removeprefix("/"), "rb") as stream:
        raw = stream.read(64 * receipt.MIB + 1)
    receipt.require(8 <= len(raw) <= 64 * receipt.MIB and raw[:8] == b"\0asm\1\0\0\0",
                    "invalid candidate WASM expansion")
    profile = {"pack": record["files"][PACK[1:]],
               "raw": {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}}
    del raw
    (scratch / "profile.json").write_text(json.dumps(profile))
    subprocess.run(["node", str(SCRIPTS / "test-rh-latex-sdk-probe.mjs"),
                    str(scratch), str(scratch / "profile.json")], check=True, timeout=45)
    hits = Counter()

    class Handler(SimpleHTTPRequestHandler):
        def translate_path(self, path):
            name = DIAGNOSTICS.get(urlsplit(path).path)
            return str(scratch / name) if name else super().translate_path(path)

        def end_headers(self):
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; "
                             "worker-src 'self' blob:; connect-src 'self' https://packages.siglum.org; "
                             "object-src 'none'; base-uri 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def send_response(self, code, message=None):
            if code == 200:
                hits[urlsplit(self.path).path] += 1
            super().send_response(code, message)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(site))) as server, sync_playwright() as p:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch()
        for fixture, engine in CASES.items():
            previous = hits.copy()
            attempts = []
            context = browser.new_context(service_workers="block")
            try:
                def no_raw(route):
                    attempts.append(urlsplit(route.request.url).path)
                    route.abort()
                context.route("**/busytex.wasm", no_raw)
                context.route("**/icu-rebuilt.wasm", no_raw)
                page = context.new_page()
                page.set_default_timeout(120000)
                response = page.goto(origin + "/sdk-probe.html", wait_until="domcontentloaded")
                assert response and response.ok, "SDK probe page missing"
                page.wait_for_function("() => typeof window.rhmathDirectSdkProbe === 'function'")
                page.evaluate("(id)=>{void window.rhmathDirectSdkProbe(id).then(r=>window.sdkResult=r)}", fixture)
                page.wait_for_function("() => window.sdkResult !== undefined", timeout=120000)
                result = page.evaluate("window.sdkResult")
                state = page.evaluate("window.rhmathDirectSdkState()")
                assert result["success"] and state["phase"] == "done", (fixture, result.get("error"), result.get("errors", [])[-8:])
                pdf = bytes(result["pdf"])
                assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF") and len(pdf) <= 2 * receipt.MIB
                result_text = subprocess.check_output(["pdftotext", "-", "-"], input=pdf, timeout=20).decode()
                assert result["marker"] in "".join(result_text.split()), fixture
                required = {PACK, STATIC + "worker-matching.js", STATIC + "icu-rebuilt.js",
                            STATIC + "icudt78l.dat", STATIC + "icu-matching/" + engine + ".fmt"}
                assert not attempts and required <= (hits - previous).keys(), (fixture, attempts, required - (hits - previous).keys())
                print(f"PASS replayed packed SDK {fixture}: {len(pdf)} PDF bytes, verified text", flush=True)
            finally:
                context.close()
        browser.close()
    receipt.require(hits[PACK] == len(CASES), "expected one packed WASM request per cold SDK context")
    print(json.dumps({"scope": "replayed candidate SDK only", "releaseReady": False,
                      "run": record["run"], "fixtures": list(CASES), "wasm": profile,
                      "packedRequests": hits[PACK], "rawRequests": 0}), flush=True)


if __name__ == "__main__":
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    site = Path(os.environ.get("RHMATH_LATEX_DIST", str(temp / "candidate-site"))).resolve(strict=True)
    archive = temp / "downloaded-preview"
    sealed = receipt.verify_preview(archive / "matching-workbench", replay.read_record(archive, replay.TESTED_FILE),
                                    receipt.workflow_identity())
    with tempfile.TemporaryDirectory(prefix="rh-sdk-test-", dir=temp) as scratch:
        probe(site, sealed, Path(scratch))
