#!/usr/bin/env python3
"""Zero-dependency Python SDK & CLI for Midjourney V9, V8.2, V7 & Async Grid via ModelPop AI (no Discord required)."""

from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

DEFAULT_BASE_URL = "https://modelpop.dev"
ALLOWED_MODELS = {"midjourney-imagine-v9", "midjourney-imagine-v8.2", "midjourney-imagine-v7", "midjourney-imagine"}
ASYNC_MODELS = {"midjourney-imagine"}
DONE_STATUSES = {"completed", "succeeded", "success", "done"}
FAIL_STATUSES = {"failed", "fail", "failure", "error", "expired", "cancelled", "canceled"}
TRANSIENT_HTTP_CODES = {429, 500, 502, 503, 504}
V7_FORBIDDEN_FLAGS = ("--hd", "--cref", "--stop")


class TransientAPIError(RuntimeError):
    """Raised on retryable HTTP 429/5xx or non-JSON upstream responses."""


def is_trusted_auth_url(target_url: str, base_url: str = DEFAULT_BASE_URL) -> bool:
    """Return True ONLY when target_url is HTTPS on modelpop.dev or the configured base_url host."""
    parsed = urllib.parse.urlsplit(target_url)
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False
    base_host = (urllib.parse.urlsplit(base_url).hostname or "").strip().lower().rstrip(".")
    return host == "modelpop.dev" or host.endswith(".modelpop.dev") or (bool(base_host) and host == base_host)


def build_download_headers(download_url: str, api_key: str, base_url: str = DEFAULT_BASE_URL) -> dict[str, str]:
    """Attach Authorization Bearer ONLY for trusted ModelPop hosts (never leak keys to third-party CDNs)."""
    headers = {"User-Agent": "midjourney-rest-api-python/1.0.0"}
    if is_trusted_auth_url(download_url, base_url):
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def inspect_mj_flag(prompt: str, names: tuple[str, ...]) -> tuple[bool, bool]:
    """Scan whitespace/comma/semicolon-separated Midjourney tokens (last flag wins)."""
    present = False
    active = False
    for tok in re.split(r"[\s,;]+", prompt or ""):
        low = tok.lower()
        for name in names:
            prefix = f"--{name}"
            if low == prefix:
                present = True
                active = True
            elif low.startswith(prefix + "="):
                present = True
                active = low[len(prefix) + 1 :].strip() not in ("false", "0", "no", "off")
    return present, active


def build_midjourney_request(
    *,
    prompt: str,
    model: str = "midjourney-imagine-v9",
    aspect_ratio: str = "",
    resolution: str = "1K",
    image: str = "",
    images: list[str] | None = None,
    n: int | None = None,
) -> dict[str, Any]:
    """Validate inputs pre-flight ($0) and return {'endpoint', 'body', 'is_async'}."""
    clean_model = (model or "").strip()
    clean_prompt = (prompt or "").strip()
    clean_ratio = (aspect_ratio or "").strip()
    clean_res = (resolution or "1K").strip().upper()
    clean_image = (image or "").strip()
    raw_refs = [clean_image] + [str(u or "").strip() for u in (images or [])]
    refs: list[str] = []
    for u in raw_refs:
        if u and u not in refs:
            refs.append(u)

    if not clean_prompt:
        raise ValueError("Prompt must be non-empty.")
    lower = clean_model.lower()
    if lower not in ALLOWED_MODELS:
        raise ValueError(f"Unsupported Midjourney model {clean_model!r}; expected one of {sorted(ALLOWED_MODELS)}.")
    if clean_res not in {"1K", "2K"}:
        raise ValueError(f"Unsupported resolution {resolution!r}; expected '1K' or '2K' (4K is rejected at $0).")

    is_async = lower in ASYNC_MODELS
    if not is_async and n is not None and int(n) not in (1, 4):
        raise ValueError(
            f"{clean_model} returns 4 standalone PNGs per call (n={n} rejected pre-flight at $0; omit n or set n=1 / n=4)."
        )

    _, four_k_active = inspect_mj_flag(clean_prompt, ("4k", "uhd"))
    hd_present, hd_active = inspect_mj_flag(clean_prompt, ("hd",))

    if lower == "midjourney-imagine-v7":
        bad: list[str] = []
        if hd_active:
            bad.append("--hd")
        if four_k_active:
            bad.append("--4k")
        for flag in ("--cref", "--stop"):
            if re.search(rf"(?:^|[\s,;]){re.escape(flag)}(?:=[^\s,;]+)?(?:$|[\s,;])", clean_prompt, re.IGNORECASE):
                bad.append(flag)
        if clean_res == "2K" and "--hd" not in bad:
            bad.append("--hd (resolution=2K)")
        if bad:
            raise ValueError(
                f"midjourney-imagine-v7 does not support {', '.join(bad)} (rejected pre-flight at $0). "
                "Remove unsupported flags/2K resolution or switch to midjourney-imagine-v9 or midjourney-imagine-v8.2."
            )

    if lower in {"midjourney-imagine-v9", "midjourney-imagine-v8.2"} and four_k_active:
        raise ValueError(
            f"{clean_model} supports 1K (default) and native 2K (--hd) only; --4k/--uhd is rejected at $0."
        )

    if lower in {"midjourney-imagine-v9", "midjourney-imagine-v8.2"}:
        if clean_res == "1K" and hd_active:
            raise ValueError(f"{clean_model} has conflicting resolution (1K) and 2K/--hd parameters.")
        if clean_res == "2K" and hd_present and not hd_active:
            raise ValueError(f"{clean_model} has conflicting resolution (2K) and disabled --hd flag.")

    if is_async and refs:
        raise ValueError(
            "Async midjourney-imagine (/generations) does not support reference images (rejected pre-flight at $0). "
            "Switch to midjourney-imagine-v9 or midjourney-imagine-v8.2 for image/style references."
        )
    if is_async and clean_res == "2K":
        raise ValueError(
            "Async midjourney-imagine (/generations) produces standard 4-image grids (not 2K --hd). "
            "Switch to midjourney-imagine-v9 or midjourney-imagine-v8.2 for native 2K --hd output."
        )
    if not is_async and len(refs) > 4:
        raise ValueError(f"{clean_model} supports at most 4 reference image URLs (got {len(refs)}).")
    for ref_url in refs:
        if not ref_url.lower().startswith("https://"):
            raise ValueError(f"Reference image must be a public https:// URL (got {ref_url[:40]!r}).")

    effective_prompt = clean_prompt
    if clean_ratio and clean_ratio.lower() != "auto":
        if not re.search(r"(?:^|[\s,;])--(?:ar|aspect)(?:=[^\s,;]+)?(?:$|[\s,;])", effective_prompt, re.IGNORECASE):
            effective_prompt = f"{effective_prompt} --ar {clean_ratio}"

    if not is_async and lower != "midjourney-imagine-v7" and clean_res == "2K" and not hd_active:
        effective_prompt = f"{effective_prompt} --hd"

    body: dict[str, Any] = {"model": clean_model, "prompt": effective_prompt}
    if is_async:
        body["n"] = 1
        endpoint = "/generations"
    else:
        endpoint = "/v1/images/generations"
        if len(refs) == 1:
            body["image"] = refs[0]
        elif len(refs) > 1:
            body["images"] = refs

    return {"endpoint": endpoint, "body": body, "is_async": is_async}


def extract_image_items(payload: Any) -> list[dict[str, str]]:
    """Extract [{'url': ...} | {'b64_json': ...}] from OpenAI sync or /generations async responses."""
    items: list[dict[str, str]] = []
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for el in node:
                walk(el)
            return
        if not isinstance(node, dict):
            return
        if isinstance(node.get("b64_json"), str) and node["b64_json"]:
            sig = f"b64:{len(node['b64_json'])}:{node['b64_json'][:24]}"
            if sig not in seen:
                seen.add(sig)
                items.append({"b64_json": node["b64_json"]})
        for key in ("url", "image_url", "output_url"):
            val = node.get(key)
            if isinstance(val, str) and val.lower().startswith("https://") and val not in seen:
                seen.add(val)
                items.append({"url": val})
        for key in ("data", "images", "output", "outputs", "result", "results"):
            if key in node:
                walk(node[key])

    walk(payload)
    return items


def _request_json(
    method: str,
    url: str,
    api_key: str,
    payload: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "midjourney-rest-api-python/1.0.0",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise TransientAPIError(f"Non-JSON response from {url}: {raw[:240]}") from exc
            if not isinstance(parsed, dict):
                raise TransientAPIError(f"Unexpected JSON payload type from {url}: {type(parsed).__name__}")
            return parsed
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code in TRANSIENT_HTTP_CODES:
            raise TransientAPIError(f"Transient HTTP {exc.code} on {method} {url}: {body[:300]}") from exc
        raise RuntimeError(f"HTTP {exc.code} on {method} {url}: {body[:500]}") from exc
    except urllib.error.URLError as exc:
        raise TransientAPIError(f"Network error on {method} {url}: {exc}") from exc


def generate_midjourney(
    *,
    prompt: str,
    model: str = "midjourney-imagine-v9",
    aspect_ratio: str = "",
    resolution: str = "1K",
    image: str = "",
    n: int | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    idempotency_key: str | None = None,
    poll_interval: float = 5.0,
    timeout_sec: float = 600.0,
    request_fn=_request_json,
    sleep_fn=time.sleep,
) -> dict[str, Any]:
    key = (api_key or os.environ.get("MODELPOP_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("Set MODELPOP_API_KEY (create one at https://modelpop.dev).")
    root = (base_url or os.environ.get("MODELPOP_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    spec = build_midjourney_request(
        prompt=prompt,
        model=model,
        aspect_ratio=aspect_ratio,
        resolution=resolution,
        image=image,
        n=n,
    )
    idem = idempotency_key or f"mj-{uuid.uuid4().hex[:16]}"
    create_url = f"{root}{spec['endpoint']}"

    # Retry transient 429/5xx on POST safely thanks to deterministic Idempotency-Key.
    # Sync Midjourney V8.2 (--hd 2K 4-image calls) can run >3 min at peak, so match backend 600s timeout.
    post_timeout = int(max(60, timeout_sec)) if not spec["is_async"] else 180
    created: dict[str, Any] | None = None
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            created = request_fn("POST", create_url, key, spec["body"], idem, post_timeout)
            break
        except TransientAPIError as exc:
            last_err = exc
            if attempt < 2:
                sleep_fn(min(2.0 * (attempt + 1), poll_interval))
    if created is None:
        raise RuntimeError(f"Midjourney create failed after retries: {last_err}")

    if not spec["is_async"]:
        images = extract_image_items(created)
        return {
            "model": spec["body"]["model"],
            "endpoint": spec["endpoint"],
            "idempotency_key": idem,
            "images": images,
            "raw": created,
        }

    task_id = str(created.get("id") or created.get("task_id") or (created.get("data") or {}).get("id") or "").strip()
    if not task_id:
        raise RuntimeError(f"Missing async task id from {create_url}: {created}")

    deadline = time.monotonic() + timeout_sec
    last_status = str(created.get("status") or "submitted").lower()
    state = created
    while time.monotonic() < deadline:
        images = extract_image_items(state)
        if last_status in DONE_STATUSES or (images and last_status not in FAIL_STATUSES):
            return {
                "model": spec["body"]["model"],
                "endpoint": spec["endpoint"],
                "task_id": task_id,
                "idempotency_key": idem,
                "status": last_status,
                "images": images,
                "raw": state,
            }
        if last_status in FAIL_STATUSES:
            raise RuntimeError(f"Midjourney task {task_id} failed (auto $0 refunded): {state}")
        sleep_fn(poll_interval)
        try:
            state = request_fn("GET", f"{root}/generations/{task_id}", key, None, None, 60)
            last_status = str(state.get("status") or (state.get("data") or {}).get("status") or "").lower()
        except TransientAPIError:
            continue

    raise TimeoutError(
        f"Timed out after {timeout_sec:.0f}s waiting for Midjourney task {task_id} (last_status={last_status!r}). "
        f"Poll GET {root}/generations/{task_id} before retrying."
    )


def save_images(images: list[dict[str, str]], out_path: str, api_key: str, base_url: str = DEFAULT_BASE_URL) -> list[str]:
    saved: list[str] = []
    base = pathlib.Path(out_path)
    for idx, item in enumerate(images, start=1):
        target = base if len(images) == 1 else base.with_name(f"{base.stem}_{idx}{base.suffix or '.png'}")
        if "b64_json" in item:
            target.write_bytes(base64.b64decode(item["b64_json"]))
        elif "url" in item:
            headers = build_download_headers(item["url"], api_key, base_url)
            req = urllib.request.Request(item["url"], headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=120) as resp:
                target.write_bytes(resp.read())
        saved.append(str(target))
    return saved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Midjourney V9 / V8.2 / V7 / Async Grid REST CLI via ModelPop AI")
    parser.add_argument("--prompt", required=True, help="Midjourney prompt (V9 supports --thinking and --q 2 at $0 extra)")
    parser.add_argument("--model", default="midjourney-imagine-v9", choices=sorted(ALLOWED_MODELS))
    parser.add_argument("--ratio", default="", help="Aspect ratio (e.g. 16:9, 1:1, 9:16)")
    parser.add_argument("--resolution", default="1K", choices=["1K", "2K"], help="1K or 2K (--hd on v9 / v8.2)")
    parser.add_argument("--image", default="", help="Optional public https:// single reference URL (sync v9 / v8.2)")
    parser.add_argument("--idempotency-key", default="", help="Optional Idempotency-Key for 24h $0 replay")
    parser.add_argument("--out", default="", help="Optional output file path (e.g. output.png)")
    parser.add_argument("--timeout", type=float, default=600.0, help="Request / async poll timeout in seconds (default 600)")
    args = parser.parse_args(argv)

    result = generate_midjourney(
        prompt=args.prompt,
        model=args.model,
        aspect_ratio=args.ratio,
        resolution=args.resolution,
        image=args.image,
        idempotency_key=args.idempotency_key or None,
        timeout_sec=args.timeout,
    )
    if args.out and result["images"]:
        key = os.environ.get("MODELPOP_API_KEY", "").strip()
        root = os.environ.get("MODELPOP_BASE_URL", DEFAULT_BASE_URL)
        result["saved_files"] = save_images(result["images"], args.out, key, root)
    print(json.dumps({k: v for k, v in result.items() if k != "raw"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
