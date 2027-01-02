"""Local positive and negative contract checks for the candidate-only SDK route."""
from gzip import compress
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from rhmath_matched_sdk_transport import MAGIC, PACK_PATH, deliver, identity, packed_identity, verify_response

ORIGIN = "http://127.0.0.1:8080"
TARGET = ORIGIN + PACK_PATH
PACK = compress(MAGIC)
PROFILE = {"pack": identity(PACK), "raw": identity(MAGIC)}


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.request = SimpleNamespace(url=TARGET, method="GET", redirected_from=None, headers={})
        self.response = Mock(url=TARGET, status=200,
                             headers={"content-length": str(len(PACK))})
        self.response.body.return_value = PACK

    def test_complete_response_and_controlled_delivery(self):
        self.assertEqual(packed_identity(PACK, PROFILE["pack"]), PROFILE)
        self.assertEqual(verify_response(self.response, self.request, TARGET, PROFILE), PACK)
        route = Mock(request=self.request)
        route.fetch.return_value = self.response
        self.assertEqual(deliver(route, TARGET, PROFILE), PROFILE)
        self.assertEqual(route.fulfill.call_args.kwargs["body"], PACK)
        self.response.dispose.assert_called_once()

    def test_reject_partial_response_redirect_and_encoded_response(self):
        initial=self.response.headers.copy()
        for bad in ({"status":206}, {"url":TARGET+"?other=1"},
                    {"headers":{**initial,"content-range":"bytes 0-1/20"}},
                    {"headers":{**initial,"content-encoding":"gzip"}},
                    {"headers":{"content-length":str(len(PACK)+1)}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                response = Mock(**({"url": TARGET, "status": 200, "headers": initial} | bad))
                verify_response(response, self.request, TARGET, PROFILE)

    def test_reject_range_and_non_get(self):
        for key, value in (("method","POST"), ("headers",{"range":"bytes=0-1"}),
                           ("redirected_from",object())):
            with self.subTest(key=key), self.assertRaises(ValueError):
                request=SimpleNamespace(**(vars(self.request)|{key:value}))
                route = Mock(request=request)
                try:
                    deliver(route, TARGET, PROFILE)
                finally:
                    route.fetch.assert_not_called()
                    route.fulfill.assert_not_called()

    def test_reject_pack_and_raw_digest_mismatch(self):
        for profile in ({"pack":identity(PACK+b"x"),"raw":PROFILE["raw"]},
                        {"pack":PROFILE["pack"],"raw":identity(MAGIC+b"x")}):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                verify_response(self.response,self.request,TARGET,profile)
        invalid=compress(b"not a WASM")
        with self.assertRaises(ValueError):
            packed_identity(invalid,identity(invalid))


if __name__ == "__main__":
    unittest.main()
