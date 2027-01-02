"""Run 18 real Chromium toolbox UI flows with synthetic private-service replies.

Every request is fulfilled or aborted in-process. No credentials, listening
server, production endpoint, or native provider is used.
"""
import base64
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1] / "cloudflare-rh"
ORIGIN = "https://toolbox-fixture.invalid"
API = "/rhmath-private-native/professional"
TOKEN = "fixture-not-a-real-secret-" + "0" * 16
PDF = b"%PDF-1.4\n% synthetic transport fixture\n%%EOF\n"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=")
buf = BytesIO()
with ZipFile(buf, "w") as archive:
    archive.writestr("fixture.txt", "synthetic document")
ZIP = buf.getvalue()

# Format, operation, expected returned engine, server filename, displayed/downloaded result.
CASES = {
    "contract-verify": ("pdf", "pdf-verify-signature", "pyHanko", "signature-report.json", "unsigned"),
    "pdf-verify-signature": ("pdf", "pdf-verify-signature", "pyHanko", "signature-report.json", "rhmath-pdf-signature-v1"),
    "portrait-selfie": ("png", "portrait-selfie", "LiteRT", "portrait-selfie.png", "rhmath-portrait-selfie.png"),
    "portrait-mask": ("png", "portrait-mask", "ONNX Runtime", "portrait-mask.png", "rhmath-portrait-mask.png"),
    "ocr-image": ("png", "paddleocr", "PaddleOCR", "recognized.md", "fixture OCR"),
    "ocr-pdf-paddle": ("pdf", "paddleocr", "PaddleOCR", "recognized.md", "fixture OCR"),
    "ocr-pdf-mineru": ("pdf", "mineru", "MinerU", "recognized.md", "fixture OCR"),
    "pdf-encrypt": ("pdf", "pdf-encrypt", "pikepdf", "encrypted.pdf", "encrypted.pdf"),
    "pdf-decrypt": ("pdf", "pdf-decrypt", "pikepdf", "decrypted.pdf", "decrypted.pdf"),
}
for fmt, odf in (("docx", "odt"), ("xlsx", "ods"), ("pptx", "odp")):
    CASES[f"{fmt}-render-pdf"] = (fmt, "office-pdf", "LibreOffice", "converted.pdf", f"rhmath-{fmt}-rendered.pdf")
    CASES[f"{fmt}-odf"] = (fmt, "office-odf", "LibreOffice", f"converted.{odf}", f"rhmath-converted.{odf}")
    CASES[f"{fmt}-compress"] = (fmt, "office-compress", "ZIP", f"compressed.{fmt}", f"rhmath-compressed.{fmt}")

def create_zip_input():
    more = BytesIO()
    with ZipFile(more, "w") as archive:
        archive.writestr("fixture.txt", "synthetic document" * 20)
    return more.getvalue()

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
    context = browser.new_context(accept_downloads=True, service_workers="block", viewport={"width": 390, "height": 844})
    page = context.new_page()
    page.set_default_timeout(7000)
    errors, unexpected, calls = [], [], []
    current = None
    status = 200
    approve = False

    def handle(route):
        req = route.request
        parsed = urlsplit(req.url)
        path = parsed.path
        if f"{parsed.scheme}://{parsed.netloc}" != ORIGIN:
            unexpected.append(req.url)
            return route.abort()
        if path == API and req.method == "POST":
            calls.append((req.header_value("authorization"), req.post_data_json))
            if status != 200:
                return route.fulfill(status=status, body="fixture")
            _, _, engine, filename, _ = CASES[current]
            suffix = filename.rsplit(".", 1)[1]
            raw = {"pdf": PDF, "png": PNG, "md": b"fixture OCR <b>plain text</b>"}.get(suffix, ZIP)
            if suffix == "json":
                raw = json.dumps({"schema": "rhmath-pdf-signature-v1", "fileSha256": sha256(PDF).hexdigest(),
                                  "signatureCount": 0, "signatures": []}).encode()
            body = json.dumps({"engine": engine, "filename": filename, "scope": "synthetic fixture",
                               "data": base64.b64encode(raw).decode()}).encode()
            return route.fulfill(status=200, content_type="application/json", headers={"Content-Length": str(len(body))}, body=body)
        if req.method == "GET" and path == "/rh-directory-query.js":
            return route.fulfill(path=ROOT / "public/rh-directory-query.js", content_type="application/javascript")
        if req.method != "GET" or not path.startswith("/toolbox/") or ".." in PurePosixPath(path).parts:
            unexpected.append(req.url)
            return route.abort()
        name = path.removeprefix("/toolbox/") or "index.html"
        aliases = {"ocr.mjs": "toolbox-ocr.js", "latex-ai-professional.js": "latex-ai-professional.js"}
        file = ROOT / "src" / aliases[name] if name in aliases else ROOT / "public/toolbox" / name
        if not file.is_file():
            unexpected.append(req.url)
            return route.abort()
        return route.fulfill(path=file, content_type="text/html" if name.endswith(".html") else "application/javascript")

    context.route("**/*", handle)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: dialog.accept() if approve else dialog.dismiss())
    page.goto(ORIGIN + "/toolbox/")
    assert set(page.evaluate("async()=> (await import('/toolbox/toolbox-catalog.js')).ALL_TOOLS.filter(x=>x.private).map(x=>x.id)")) == set(CASES)

    for current, (fmt, op, _, filename, expected) in CASES.items():
        page.goto(ORIGIN + "/toolbox/?tool=" + current)
        fields = page.locator("#fields input")
        secret = fields.nth(1)
        run = page.locator("#run")
        label = page.locator("#status")
        raw = {"pdf": PDF, "png": PNG}.get(fmt, create_zip_input())
        fields.first.set_input_files({"name": f"fixture.{fmt}", "mimeType": "application/octet-stream", "buffer": raw})
        before = len(calls)
        run.click()
        expect(label).to_contain_text("请输入私有原生服务令牌")
        assert len(calls) == before, current

        def enter():
            secret.fill(TOKEN)
            if op in ("pdf-encrypt", "pdf-decrypt"):
                fields.nth(2).fill("fixture-owner-pass")
            if op == "pdf-encrypt":
                fields.nth(3).fill("fixture-reader-pass")

        approve = False
        enter()
        run.click()
        expect(label).to_have_text("未授权发送文件")
        assert len(calls) == before, current
        for field in page.locator("#fields input[type=password]").all():
            expect(field).to_have_value("")

        approve = True
        enter()
        run.click()
        expect(label).to_have_text(re.compile(r"^完成"), timeout=10000)
        assert len(calls) == before + 1, current
        bearer, task = calls[-1]
        assert bearer == f"Bearer {TOKEN}" and task["op"] == op and base64.b64decode(task["data"]) == raw, current
        for field in page.locator("#fields input[type=password]").all():
            expect(field).to_have_value("")
        assert page.url == ORIGIN + "/toolbox/?tool=" + current
        if filename.endswith((".md", ".json")):
            expect(page.locator("#result")).to_contain_text(expected)
            expect(page.locator("#result b")).to_have_count(0)
        else:
            link = page.locator("#files a")
            expect(link).to_have_attribute("download", expected)
            with page.expect_download() as info:
                link.click()
            assert info.value.suggested_filename == expected and info.value.path().read_bytes() == (
                PNG if expected.endswith(".png") else PDF if expected.endswith(".pdf") else ZIP
            ), current

        status = 401
        enter()
        run.click()
        expect(label).to_contain_text("HTTP 401：本站私有服务令牌未通过验证")
        expect(page.locator("#result")).to_be_empty()
        expect(page.locator("#files a")).to_have_count(0)
        expect(page.locator("#download")).to_be_disabled()
        assert len(calls) == before + 2, current
        status = 200
        print(f"PASS {current}: missing token, cancelled consent, synthetic success, 401", flush=True)
    for status, reason in ((403, "无权执行此操作"), (429, "请求过于频繁"), (503, "私有服务暂不可用")):
        enter()
        run.click()
        expect(label).to_contain_text(reason)
        expect(page.locator("#result")).to_be_empty()
        expect(page.locator("#download")).to_be_disabled()
    assert len(calls) == 2 * len(CASES) + 3
    assert not errors and not unexpected, (errors, unexpected)
    browser.close()
print(f"{len(CASES)} private-tool UI contracts passed; no native service or live account verified.")
