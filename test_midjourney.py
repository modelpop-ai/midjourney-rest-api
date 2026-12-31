"""Offline unit tests for midjourney.py (V9/V8.2/V7/async guards, auth-strip, retry, timeout)."""

from __future__ import annotations

import unittest
from unittest import mock

import midjourney


class MidjourneySDKTests(unittest.TestCase):
    def test_download_headers_strip_auth_on_third_party_or_http(self) -> None:
        self.assertIn("Authorization", midjourney.build_download_headers("https://modelpop.dev/v1/media/mj.png", "sk-secret"))
        self.assertNotIn("Authorization", midjourney.build_download_headers("https://cdn.discordapp.com/mj.png", "sk-secret"))
        self.assertNotIn("Authorization", midjourney.build_download_headers("http://modelpop.dev/v1/media/mj.png", "sk-secret"))

    def test_v9_sync_four_png_contract_and_guards(self) -> None:
        spec_v9 = midjourney.build_midjourney_request(
            prompt="Minimalist alpine studio --thinking",
            model="midjourney-imagine-v9",
            aspect_ratio="16:9",
            resolution="2K",
            image="https://example.com/ref.png",
            n=4,
        )
        self.assertEqual(spec_v9["endpoint"], "/v1/images/generations")
        self.assertFalse(spec_v9["is_async"])
        self.assertEqual(spec_v9["body"]["model"], "midjourney-imagine-v9")
        self.assertIn("--ar 16:9", spec_v9["body"]["prompt"])
        self.assertIn("--hd", spec_v9["body"]["prompt"])
        self.assertEqual(spec_v9["body"]["image"], "https://example.com/ref.png")

        # n=1 is also accepted alongside n=4 / omitted n
        spec_n1 = midjourney.build_midjourney_request(prompt="Studio", model="midjourney-imagine-v9", n=1)
        self.assertEqual(spec_n1["body"]["model"], "midjourney-imagine-v9")

        # Existing --hd=true or comma-delimited --hd should NOT be duplicated
        spec_hd_eq = midjourney.build_midjourney_request(
            prompt="Alpine studio --hd=true, soft light",
            model="midjourney-imagine-v9",
            resolution="2K",
        )
        self.assertEqual(spec_hd_eq["body"]["prompt"].lower().count("--hd"), 1)

        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Studio", model="midjourney-imagine-v9", resolution="4K")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Studio --4k=false --4k", model="midjourney-imagine-v9")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Studio --4k", model="midjourney-imagine-v8.2")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Studio --hd", model="midjourney-imagine-v9", resolution="1K")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Studio --hd=false", model="midjourney-imagine-v9", resolution="2K")
        # Multi-ref (up to 4) supported across V9 / V8.2 / V7; --4k=false allowed
        spec_multi = midjourney.build_midjourney_request(
            prompt="Studio --4k=false",
            model="midjourney-imagine-v9",
            images=["https://example.com/1.png", "https://example.com/2.png"],
        )
        self.assertEqual(spec_multi["body"]["images"], ["https://example.com/1.png", "https://example.com/2.png"])
        spec_v7_refs = midjourney.build_midjourney_request(
            prompt="Studio",
            model="midjourney-imagine-v7",
            images=["https://example.com/1.png", "https://example.com/2.png"],
            n=4,
        )
        self.assertEqual(spec_v7_refs["body"]["images"], ["https://example.com/1.png", "https://example.com/2.png"])
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(
                prompt="Studio",
                model="midjourney-imagine-v9",
                images=[f"https://example.com/{i}.png" for i in range(5)],
            )
        for bad_n in (0, 2, 3, 5):
            with self.assertRaises(ValueError):
                midjourney.build_midjourney_request(prompt="Studio", model="midjourney-imagine-v9", n=bad_n)
            with self.assertRaises(ValueError):
                midjourney.build_midjourney_request(prompt="Studio", model="midjourney-imagine-v8.2", n=bad_n)
            with self.assertRaises(ValueError):
                midjourney.build_midjourney_request(prompt="Studio", model="midjourney-imagine-v7", n=bad_n)
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Studio", model="midjourney-imagine-v9", image="http://example.com/r.png")

    def test_preflight_guards_for_v82_v7_and_async(self) -> None:
        spec_v82 = midjourney.build_midjourney_request(
            prompt="Brutalist library",
            model="midjourney-imagine-v8.2",
            aspect_ratio="16:9",
            resolution="2K",
            image="https://example.com/ref.png",
        )
        self.assertEqual(spec_v82["endpoint"], "/v1/images/generations")
        self.assertFalse(spec_v82["is_async"])
        self.assertIn("--ar 16:9", spec_v82["body"]["prompt"])
        self.assertIn("--hd", spec_v82["body"]["prompt"])
        self.assertEqual(spec_v82["body"]["image"], "https://example.com/ref.png")

        for bad_prompt in ("Castle --hd", "Portrait --cref https://x.com/a.png", "City --stop 80"):
            with self.assertRaises(ValueError):
                midjourney.build_midjourney_request(prompt=bad_prompt, model="midjourney-imagine-v7")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Castle", model="midjourney-imagine-v7", resolution="2K")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Castle", model="midjourney-imagine", image="https://example.com/r.png")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Castle", model="midjourney-imagine", resolution="2K")
        with self.assertRaises(ValueError):
            midjourney.build_midjourney_request(prompt="Castle", model="midjourney-imagine-v8.2", image="http://example.com/r.png")

    def test_transient_post_and_poll_errors_retry_cleanly(self) -> None:
        events = [
            midjourney.TransientAPIError("HTTP 502 on POST"),
            {"id": "mj_job_1", "status": "submitted"},
            midjourney.TransientAPIError("HTTP 503 on poll"),
            {"id": "mj_job_1", "status": "completed", "data": [{"url": "https://modelpop.dev/v1/media/mj_1.png"}]},
        ]
        calls = []

        def fake_req(method, url, key, payload, idem, timeout):
            calls.append((method, url, idem))
            nxt = events.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        out = midjourney.generate_midjourney(
            prompt="Minimalist pavilion",
            model="midjourney-imagine",
            api_key="sk-test",
            idempotency_key="mj-idem-1",
            poll_interval=0.01,
            timeout_sec=30.0,
            request_fn=fake_req,
            sleep_fn=lambda _: None,
        )
        self.assertEqual(out["task_id"], "mj_job_1")
        self.assertEqual(out["images"], [{"url": "https://modelpop.dev/v1/media/mj_1.png"}])
        self.assertEqual(calls[0][2], "mj-idem-1")
        self.assertEqual(calls[1][2], "mj-idem-1")

    def test_async_timeout_raises_explicit_timeout_error(self) -> None:
        clock = iter([100.0, 100.0, 102.0, 110.0])

        def fake_req(method, url, key, payload, idem, timeout):
            return {"id": "mj_slow", "status": "in_progress"}

        with mock.patch.object(midjourney.time, "monotonic", side_effect=lambda: next(clock, 200.0)):
            with self.assertRaises(TimeoutError) as ctx:
                midjourney.generate_midjourney(
                    prompt="Slow grid",
                    model="midjourney-imagine",
                    api_key="sk-test",
                    poll_interval=0.01,
                    timeout_sec=5.0,
                    request_fn=fake_req,
                    sleep_fn=lambda _: None,
                )
        self.assertIn("mj_slow", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
