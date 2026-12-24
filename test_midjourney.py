"""Offline unit tests for midjourney.py (V8.2/V7/async guards, auth-strip, retry, timeout)."""

from __future__ import annotations

import unittest
from unittest import mock

import midjourney


class MidjourneySDKTests(unittest.TestCase):
    def test_download_headers_strip_auth_on_third_party_or_http(self) -> None:
        self.assertIn("Authorization", midjourney.build_download_headers("https://modelpop.dev/v1/media/mj.png", "sk-secret"))
        self.assertNotIn("Authorization", midjourney.build_download_headers("https://cdn.discordapp.com/mj.png", "sk-secret"))
        self.assertNotIn("Authorization", midjourney.build_download_headers("http://modelpop.dev/v1/media/mj.png", "sk-secret"))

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
