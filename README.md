# Midjourney REST API SDK & CLI — No Discord Required (`midjourney-rest-api`)

Minimal, zero-dependency **Python** and **Node.js 18+** CLI & SDK for **Midjourney V9 (`midjourney-imagine-v9`), V8.2, V7, and Async Grid (`midjourney-imagine`)** over clean REST endpoints — **no Discord bots, no Discord cookies, `$0/month` subscription, `0%` top-up fee**, built-in `Idempotency-Key` retry protection, and automatic **`$0` refunds on failed jobs**.

- **Midjourney V9 / V8.2 Prompt & API Spec Hub:** https://modelpop.dev/prompts/model/midjourney
- **Live Midjourney V9 Pricing & Calculator (`GET /api/pricing`):** https://modelpop.dev/pricing/midjourney-imagine-v9
- **Midjourney Provider Hub:** https://modelpop.dev/providers/midjourney
- **30-Day Public `$0` Failure Refund Telemetry:** https://modelpop.dev/api/public/reliability
- **V9 vs V8.2 Pricing & Single-Asset Guide:** https://modelpop.dev/blog/midjourney-v9-vs-v8-2-rest-api-without-discord-2026
- **V8.2 vs V7 Flag & Pricing Deep Dive:** https://modelpop.dev/blog/midjourney-v8-2-vs-v7-rest-api-without-discord-2026

---

## Live Pricing Comparison (`2026-12-31`)

| Model | Mode & Endpoint | Live USD Rate | `$10` Prepaid Output | Key Notes |
| :--- | :--- | :---: | :---: | :--- |
| **`midjourney-imagine-v9`** *(Flagship)* | Sync `POST /v1/images/generations` | **`$0.049/call`** 1K · **`--hd` 2K `$0.075/call`** | **~204 1K** or **~133 2K** standalone artworks | Returns **1 standalone zero-watermark artwork/call**; **`--thinking` & `--q 2` at `$0` extra**; single ref image supported (`4K` & `n>1` rejected at `$0`) |
| **`midjourney-imagine-v8.2`** | Sync `POST /v1/images/generations` | **`$0.045/img`** (`$0.18`/4-img 1K) · **`--hd` 2K `$0.056/img`** (`$0.224`/4-img) | ~220 sync images (55 1K calls) | Returns 4 separate images/call; supports `--ar`, `--hd` (native 2K), `--sref`, `--cref`, `--stylize`, `Idempotency-Key` |
| **`midjourney-imagine-v7`** | Sync `POST /v1/images/generations` | **`$0.045/img`** (`$0.18`/4-img 1K) | ~220 sync images (55 calls) | 1K only (`--hd`, `--cref`, `--stop` rejected pre-flight at `$0`) |
| **`midjourney-imagine`** | Async `POST /generations` + poll | **`$0.045/grid`** (4-image grid) | **~222 grids (888 images)** | Text-to-image async grid (reference images rejected pre-flight at `$0`) |

*Honest apples-to-apples positioning: Midjourney has no official public REST API (official plans require a `$10–$60/mo` Discord subscription where a Fast job outputs a 4-image grid). When your app only needs **1 finished standalone artwork**, `midjourney-imagine-v9` at `$0.049` (1K) / `$0.075` (2K `--hd`) is **~42% / ~12% lower per API call** than `$0.085` third-party REST grid proxies — and **36%–68% lower** than `$0.117–$0.233` official HD `--thinking` GPU jobs — with zero Discord ban risk. Need 4-image grids at lowest batch cost? Use `midjourney-imagine` (`$0.045/grid`). Track daily pricing at [ModelPop AI](https://modelpop.dev/benchmarks) & [Hugging Face Space](https://huggingface.co/spaces/modelpop-ai/multimodal-ai-api-pricing-2026).*

---

## Built-In Production Guardrails (Python & Node.js)

1. **`$0` Pre-Flight Flag Validation:** Automatically blocks `midjourney-imagine-v9` calls requesting `4K` or `n > 1`, blocks `midjourney-imagine-v7` calls carrying `--hd`, `--cref`, `--stop`, or `resolution=2K`, and blocks async `midjourney-imagine` calls carrying `--image` or `resolution=2K` — **before** hitting the network.
2. **Smart `--ar` & `--hd` Flag Injection:** Pass `--ratio 16:9 --resolution 2K` cleanly and the SDK appends `--ar 16:9 --hd` without duplicating flags already in your prompt.
3. **`Idempotency-Key` + Automatic `$0` Failure Refunds:** Every `POST` attaches a deterministic `Idempotency-Key` (`24h` `$0` replay on network retries).
4. **Safe Media Downloads & Bounded Polling:** Strips `Authorization: Bearer` whenever downloading images from third-party CDN hosts, retries transient `429/5xx`/non-JSON poll responses, and raises an explicit `TimeoutError` (never silently succeeds on timeout).

---

## Quick Start — Python (Zero Dependencies Beyond Stdlib)

```bash
export MODELPOP_API_KEY="sk-your-key"   # Create at https://modelpop.dev ($5 min prepaid, Card / Apple Pay / Alipay)

# 1. Midjourney V9 Sync — 1 Standalone Native 2K (--hd) Artwork w/ --thinking ($0.075/call, --thinking $0 extra)
python midjourney.py \
  --model midjourney-imagine-v9 \
  --prompt "Architectural editorial photograph of a sunlit concrete pavilion beside still alpine water, Leica M11 35mm, natural morning mist --thinking" \
  --ratio 16:9 \
  --resolution 2K \
  --out pavilion_v9.png

# 2. Midjourney V8.2 Sync — Native 2K (--hd) 4-Image Batch ($0.224 / 4-image call)
python midjourney.py \
  --model midjourney-imagine-v8.2 \
  --prompt "Architectural editorial photograph of a sunlit concrete pavilion beside still alpine water, Leica M11 35mm, natural morning mist" \
  --ratio 16:9 \
  --resolution 2K \
  --out pavilion.png

# 3. Midjourney Async 4-Image Grid ($0.045 / grid — 888 images per $10)
python midjourney.py \
  --model midjourney-imagine \
  --prompt "Isometric miniature diorama of a late-night Tokyo ramen bar glowing in warm amber light, ultra-detailed claycraft" \
  --ratio 1:1 \
  --out ramen_grid.png
```

## Quick Start — Node.js 18+ (Zero Dependencies)

```bash
export MODELPOP_API_KEY="sk-your-key"

node midjourney.mjs \
  --model midjourney-imagine-v9 \
  --prompt "Cinematic studio product shot of brushed anodized aluminum headphones floating in soft volumetric light --thinking" \
  --ratio 16:9 \
  --resolution 2K \
  --out headphones.png
```

## Minimal `curl` Examples

### Sync V9 (`POST /v1/images/generations` — 1 Standalone Artwork)
```bash
curl -sS -X POST https://modelpop.dev/v1/images/generations \
  -H "Authorization: Bearer $MODELPOP_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: mj-v9-demo-$(date +%s)" \
  -d '{
    "model": "midjourney-imagine-v9",
    "prompt": "Minimalist Scandinavian coffee roastery interior at golden hour --ar 16:9 --hd --thinking"
  }'
```

### Sync V8.2 (`POST /v1/images/generations` — 4-Image Batch)
```bash
curl -sS -X POST https://modelpop.dev/v1/images/generations \
  -H "Authorization: Bearer $MODELPOP_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: mj-v82-demo-$(date +%s)" \
  -d '{
    "model": "midjourney-imagine-v8.2",
    "prompt": "Minimalist Scandinavian coffee roastery interior at golden hour --ar 16:9 --hd"
  }'
```

### Async 4-Image Grid (`POST /generations`)
```bash
curl -sS -X POST https://modelpop.dev/generations \
  -H "Authorization: Bearer $MODELPOP_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: mj-async-demo-$(date +%s)" \
  -d '{
    "model": "midjourney-imagine",
    "prompt": "Minimalist Scandinavian coffee roastery interior at golden hour --ar 16:9",
    "n": 1
  }'
```

Poll `GET https://modelpop.dev/generations/<id>` every 5 seconds until `status` is `completed`.

---

## Ecosystem Integrations (All MIT Open-Source)

- **ComfyUI Custom Nodes & Drag-and-Drop JSONs (`v1.0.4`):** https://github.com/modelpop-ai/comfyui-modelpop
- **n8n Community Node (`n8n-nodes-modelpop@1.0.7`):** https://github.com/modelpop-ai/n8n-nodes-modelpop
- **Hosted Remote HTTP MCP (`https://modelpop.dev/mcp`, `v1.1.12`) & npm Server:** https://github.com/modelpop-ai/modelpop-mcp-server
- **Agent Skills (`npx skills add modelpop-ai/skills`):** https://github.com/modelpop-ai/skills
- **Companion Zero-Dependency SDKs:** [`magi-2-api`](https://github.com/modelpop-ai/magi-2-api) · [`happywan-api`](https://github.com/modelpop-ai/happywan-api) · [`nano-banana-3-api`](https://github.com/modelpop-ai/nano-banana-3-api)

## License

MIT
