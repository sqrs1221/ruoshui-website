"""Verified same-origin gzip pack transport for the candidate SDK differential."""
import gzip
import hashlib
import io

PACK_PATH = "/static/latex/icu-rebuilt.wasm.pack"
MAX_PACK = 25 * 1024 * 1024
MAX_RAW = 64 * 1024 * 1024
MAGIC = b"\0asm\1\0\0\0"


def identity(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def packed_identity(body, expected):
    if not 0 < len(body) <= MAX_PACK or identity(body) != expected:
        raise ValueError("Unexpected packed WASM bytes")
    with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
        raw = stream.read(MAX_RAW + 1)
    if not len(MAGIC) <= len(raw) <= MAX_RAW or not raw.startswith(MAGIC):
        raise ValueError("Invalid unpacked WASM")
    return {"pack": expected, "raw": identity(raw)}


def verify_request(request, target):
    if (request.url != target or request.method != "GET" or
            request.redirected_from is not None or "range" in request.headers):
        raise ValueError("Unexpected matched SDK HTTP request")


def verify_response(response, request, target, profile):
    headers = response.headers
    verify_request(request, target)
    if (response.url != target or response.status != 200 or
            "content-range" in headers or headers.get("content-encoding", "identity") != "identity" or
            headers.get("content-length") != str(profile["pack"]["bytes"])):
        raise ValueError("Unexpected matched SDK HTTP response")
    body = response.body()
    if packed_identity(body, profile["pack"]) != profile:
        raise ValueError("Unpacked WASM disagrees with the matched SDK profile")
    return body


def deliver(route, target, profile):
    verify_request(route.request, target)
    response = route.fetch(max_redirects=0, max_retries=0, timeout=45000)
    try:
        body = verify_response(response, route.request, target, profile)
        route.fulfill(status=200, headers={"content-type": "application/octet-stream",
                       "content-length": str(len(body)), "cache-control": "no-store",
                       "x-content-type-options": "nosniff"}, body=body)
        return profile
    finally:
        response.dispose()
