"""Candidate-only transport probe. Never enables a Pages/R2 route or publishes a WASM."""
import argparse
import gzip
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading


PAGES_LIMIT = 25 * 1024 * 1024
WASM_MAGIC = b"\x00asm\x01\x00\x00\x00"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_candidate(root):
    root = root.resolve(strict=True)
    paths = [root / "icu-rebuilt.json", root / "icu-rebuilt.wasm"]
    for path, limit in zip(paths, (4096, 64 * 1024 * 1024), strict=True):
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError(f"Invalid candidate file: {path.name}")
    identity = json.loads(paths[0].read_bytes())
    raw = paths[1].read_bytes()
    if (identity["kind"] != "rhmath-siglum-source-diagnostic"
            or identity["assets"]["icu-rebuilt.wasm"] != {"bytes": len(raw), "sha256": digest(raw)}
            or not raw.startswith(WASM_MAGIC)):
        raise ValueError("Candidate WASM does not match the rebuilt engine manifest")
    return raw


def pack_proof(raw):
    packed = gzip.compress(raw, compresslevel=6, mtime=0)
    if len(packed) > PAGES_LIMIT:
        raise ValueError("Packed candidate exceeds the Pages per-file budget")
    if gzip.decompress(packed) != raw:
        raise ValueError("Packed candidate did not decode to the original bytes")
    return packed


APP = b"""<!doctype html><meta charset="utf-8"><script src="/app.js" defer></script><p id="result" role="status">RUNNING</p>"""
PROBE = r"""
async function validate(path, expected) {
  const res = await fetch(path, {credentials:'omit', redirect:'error', cache:'no-store'});
  if (!res.ok || res.headers.get('Content-Type')!=='application/wasm'
      || res.headers.get('Content-Encoding')!=='gzip') {await res.body?.cancel();throw Error('transport headers');}
  const bytes = new Uint8Array(await res.clone().arrayBuffer());
  const sha = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    b=>b.toString(16).padStart(2,'0')).join('');
  if (bytes.length!==expected.bytes || sha!==expected.sha256) {await res.body?.cancel();throw Error('transport content');}
  return {module:await WebAssembly.compileStreaming(res),sha};
}
(async()=>{
  const e = EXPECTED;
  const result = await validate('/candidate.wasm',e);
  if (!(result.module instanceof WebAssembly.Module)) throw Error('module was not compiled');
  for (const [route,reason] of [['/no-encoding.wasm','transport headers'],['/wrong-bytes.wasm','transport content']]) {
    let rejected=false;
    try {await validate(route,e)} catch(err) {rejected=err.message===reason;}
    if(!rejected) throw Error('negative probe accepted '+route);
  }
  document.getElementById('result').textContent = 'PASS '+result.sha;
})().catch(e=>{
  document.getElementById('result').textContent = 'FAIL '+e.message;
});
"""


def verify_browser(raw, packed, chromium=None):
    from playwright.sync_api import expect, sync_playwright
    source = PROBE.replace("EXPECTED", json.dumps({"bytes": len(raw), "sha256": digest(raw)})).encode()
    wrong = gzip.compress(raw[:-1] + bytes([raw[-1] ^ 1]), compresslevel=6, mtime=0)
    headers = {"Content-Security-Policy": "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'",
               "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            routes = {
                "/": ("text/html; charset=utf-8", APP, False),
                "/app.js": ("application/javascript; charset=utf-8", source, False),
                "/candidate.wasm": ("application/wasm", packed, True),
                "/no-encoding.wasm": ("application/wasm", b"no gzip header", False),
                "/wrong-bytes.wasm": ("application/wasm", wrong, True),
            }
            if self.path not in routes:
                self.send_error(404)
                return
            kind, body, encoded = routes[self.path]
            self.send_response(200)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if encoded:
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        task = threading.Thread(target=server.serve_forever, daemon=True)
        task.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=chromium)
                page = browser.new_page(service_workers="block")
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                expect(page.locator("#result")).to_have_text(f"PASS {digest(raw)}", timeout=60000)
                browser.close()
        finally:
            server.shutdown()
            task.join()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("engine_dir", type=Path)
    p.add_argument("--browser", action="store_true")
    p.add_argument("--chromium")
    a = p.parse_args()
    if not a.browser and a.chromium:
        p.error("--chromium requires --browser")
    raw = read_candidate(a.engine_dir)
    packed = pack_proof(raw)
    if a.browser:
        verify_browser(raw, packed, a.chromium)
    print(json.dumps({
        "kind": "siglum-gzip-transport-local-only",
        "releaseReady": False,
        "bytes": len(raw), "sha256": digest(raw),
        "gzipBytes": len(packed), "gzipSha256": digest(packed),
        "pagesFileLimit": PAGES_LIMIT,
        "chromium": "compiled + two negative transport probes" if a.browser else "NOT_RUN",
        "cloudflare": "NOT_RUN",
    }))


if __name__ == "__main__":
    main()
