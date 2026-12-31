#!/usr/bin/env node
/**
 * Zero-dependency Node.js 18+ SDK & CLI for Midjourney V9, V8.2, V7 & Async Grid via ModelPop AI (no Discord required).
 */

import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'

const BASE_URL = (process.env.MODELPOP_BASE_URL || 'https://modelpop.dev').replace(/\/+$/, '')
const ALLOWED_MODELS = new Set(['midjourney-imagine-v9', 'midjourney-imagine-v8.2', 'midjourney-imagine-v7', 'midjourney-imagine'])
const ASYNC_MODELS = new Set(['midjourney-imagine'])
const DONE = new Set(['completed', 'succeeded', 'success', 'done'])
const FAIL = new Set(['failed', 'fail', 'failure', 'error', 'expired', 'cancelled', 'canceled'])
const TRANSIENT_STATUS = new Set([429, 500, 502, 503, 504])
const V7_FORBIDDEN_FLAGS = ['--hd', '--cref', '--stop']

export function isTrustedAuthUrl(targetUrl, baseUrl = BASE_URL) {
  try {
    const parsed = new URL(targetUrl)
    if (parsed.protocol !== 'https:') return false
    const host = parsed.hostname.toLowerCase().replace(/\.$/, '')
    const baseHost = new URL(baseUrl).hostname.toLowerCase().replace(/\.$/, '')
    return host === 'modelpop.dev' || host.endsWith('.modelpop.dev') || (Boolean(baseHost) && host === baseHost)
  } catch {
    return false
  }
}

export function buildDownloadHeaders(downloadUrl, apiKey, baseUrl = BASE_URL) {
  const headers = { 'User-Agent': 'midjourney-rest-api-node/1.0.1' }
  if (isTrustedAuthUrl(downloadUrl, baseUrl)) {
    headers.Authorization = `Bearer ${apiKey}`
  }
  return headers
}

export function buildMidjourneyRequest({
  prompt,
  model = 'midjourney-imagine-v9',
  aspectRatio = '',
  resolution = '1K',
  image = '',
  n = undefined,
}) {
  const cleanPrompt = String(prompt || '').trim()
  const cleanModel = String(model || '').trim()
  const cleanRatio = String(aspectRatio || '').trim()
  const cleanRes = String(resolution || '1K').trim().toUpperCase()
  const cleanImage = String(image || '').trim()

  if (!cleanPrompt) throw new Error('Prompt is required.')
  const lower = cleanModel.toLowerCase()
  if (!ALLOWED_MODELS.has(lower)) {
    throw new Error(`Unsupported Midjourney model "${cleanModel}". Expected one of: ${[...ALLOWED_MODELS].join(', ')}`)
  }
  if (cleanRes !== '1K' && cleanRes !== '2K') {
    throw new Error(`Unsupported resolution "${resolution}". Expected 1K or 2K (4K is rejected at $0).`)
  }
  if (lower === 'midjourney-imagine-v9' && n !== undefined && Number(n) !== 1 && Number(n) !== 4) {
    throw new Error(`midjourney-imagine-v9 returns 4 standalone PNGs per call (n=${n} rejected pre-flight at $0; omit n or set n=1 / n=4).`)
  }

  const isAsync = ASYNC_MODELS.has(lower)
  if (lower === 'midjourney-imagine-v7') {
    const bad = V7_FORBIDDEN_FLAGS.filter((flag) =>
      new RegExp(`(?:^|[\\s,;])${flag.replace('-', '\\-')}(?:=[^\\s,;]+)?(?:$|[\\s,;])`, 'i').test(cleanPrompt)
    )
    if (cleanRes === '2K' && !bad.includes('--hd')) bad.push('--hd (resolution=2K)')
    if (bad.length > 0) {
      throw new Error(
        `midjourney-imagine-v7 does not support ${bad.join(', ')} (rejected pre-flight at $0). Remove unsupported flags/2K or switch to midjourney-imagine-v9 or midjourney-imagine-v8.2.`
      )
    }
  }
  if (isAsync && cleanImage) {
    throw new Error(
      'Async midjourney-imagine (/generations) does not support reference images (rejected pre-flight at $0). Switch to midjourney-imagine-v9 or midjourney-imagine-v8.2.'
    )
  }
  if (isAsync && cleanRes === '2K') {
    throw new Error(
      'Async midjourney-imagine (/generations) produces standard 4-image grids (not 2K --hd). Switch to midjourney-imagine-v9 or midjourney-imagine-v8.2.'
    )
  }
  if (cleanImage && !/^https:\/\//i.test(cleanImage)) {
    throw new Error(`Reference image must be a public https:// URL (got ${cleanImage.slice(0, 40)}).`)
  }

  let effectivePrompt = cleanPrompt
  if (cleanRatio && cleanRatio.toLowerCase() !== 'auto' && !/(?:^|[\s,;])--(?:ar|aspect)(?:=[^\s,;]+)?(?:$|[\s,;])/i.test(effectivePrompt)) {
    effectivePrompt = `${effectivePrompt} --ar ${cleanRatio}`
  }
  if (!isAsync && lower !== 'midjourney-imagine-v7' && cleanRes === '2K' && !/(?:^|[\s,;])--hd(?:=[^\s,;]+)?(?:$|[\s,;])/i.test(effectivePrompt)) {
    effectivePrompt = `${effectivePrompt} --hd`
  }

  const body = { model: cleanModel, prompt: effectivePrompt }
  const endpoint = isAsync ? '/generations' : '/v1/images/generations'
  if (isAsync) {
    body.n = 1
  } else if (cleanImage) {
    body.image = cleanImage
  }

  return { endpoint, body, isAsync }
}

export function extractImageItems(payload) {
  const items = []
  const seen = new Set()
  function walk(node) {
    if (Array.isArray(node)) {
      for (const el of node) walk(el)
      return
    }
    if (!node || typeof node !== 'object') return
    if (typeof node.b64_json === 'string' && node.b64_json) {
      const sig = `b64:${node.b64_json.length}:${node.b64_json.slice(0, 24)}`
      if (!seen.has(sig)) {
        seen.add(sig)
        items.push({ b64_json: node.b64_json })
      }
    }
    for (const k of ['url', 'image_url', 'output_url']) {
      if (typeof node[k] === 'string' && /^https:\/\//i.test(node[k]) && !seen.has(node[k])) {
        seen.add(node[k])
        items.push({ url: node[k] })
      }
    }
    for (const k of ['data', 'images', 'output', 'outputs', 'result', 'results']) {
      if (node[k] !== undefined) walk(node[k])
    }
  }
  walk(payload)
  return items
}

const defaultSleep = (ms) => new Promise((r) => setTimeout(r, ms))

export async function generateMidjourney(opts) {
  const fetchImpl = opts.fetchImpl || fetch
  const sleepImpl = opts.sleepImpl || defaultSleep
  const root = (opts.baseUrl || BASE_URL).replace(/\/+$/, '')
  const apiKey = (opts.apiKey || process.env.MODELPOP_API_KEY || '').trim()
  if (!apiKey) throw new Error('Set MODELPOP_API_KEY (create one at https://modelpop.dev).')

  const spec = buildMidjourneyRequest(opts)
  const idemKey = opts.idempotencyKey || `mj-${crypto.randomBytes(8).toString('hex')}`
  const pollIntervalMs = opts.pollIntervalMs ?? 5000
  const timeoutMs = opts.timeoutMs ?? 600_000

  let created = null
  let lastErr = null
  for (let attempt = 0; attempt < 3; attempt++) {
    const reqInit = {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${apiKey}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'Idempotency-Key': idemKey,
        'User-Agent': 'midjourney-rest-api-node/1.0.1',
      },
      body: JSON.stringify(spec.body),
    }
    if (!opts.fetchImpl && typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
      reqInit.signal = AbortSignal.timeout(Math.max(60_000, timeoutMs))
    }
    let res
    let text
    try {
      res = await fetchImpl(`${root}${spec.endpoint}`, reqInit)
      text = await res.text()
    } catch (netErr) {
      lastErr = netErr
      if (attempt < 2) {
        await sleepImpl(Math.min(2000 * (attempt + 1), pollIntervalMs))
        continue
      }
      throw netErr
    }
    let parsed
    try {
      parsed = JSON.parse(text)
    } catch {
      if (TRANSIENT_STATUS.has(res.status) && attempt < 2) {
        lastErr = new Error(`Transient HTTP ${res.status} non-JSON response`)
        await sleepImpl(Math.min(2000 * (attempt + 1), pollIntervalMs))
        continue
      }
      throw new Error(`HTTP ${res.status} non-JSON response: ${text.slice(0, 300)}`)
    }
    if (!res.ok) {
      if (TRANSIENT_STATUS.has(res.status) && attempt < 2) {
        lastErr = new Error(`Transient HTTP ${res.status}: ${JSON.stringify(parsed)}`)
        await sleepImpl(Math.min(2000 * (attempt + 1), pollIntervalMs))
        continue
      }
      throw new Error(`HTTP ${res.status}: ${JSON.stringify(parsed)}`)
    }
    created = parsed
    break
  }
  if (!created) throw lastErr || new Error('Midjourney request failed.')

  if (!spec.isAsync) {
    return {
      model: spec.body.model,
      endpoint: spec.endpoint,
      idempotencyKey: idemKey,
      images: extractImageItems(created),
      raw: created,
    }
  }

  const taskId = String(created.id || created.task_id || created?.data?.id || '').trim()
  if (!taskId) throw new Error(`Missing async task id: ${JSON.stringify(created)}`)

  let state = created
  let lastStatus = String(state.status || state?.data?.status || 'submitted').toLowerCase()
  const deadline = Date.now() + timeoutMs

  while (Date.now() < deadline) {
    const images = extractImageItems(state)
    if (DONE.has(lastStatus) || (images.length > 0 && !FAIL.has(lastStatus))) {
      return {
        model: spec.body.model,
        endpoint: spec.endpoint,
        taskId,
        idempotencyKey: idemKey,
        status: lastStatus,
        images,
        raw: state,
      }
    }
    if (FAIL.has(lastStatus)) {
      throw new Error(`Midjourney task ${taskId} failed (auto $0 refunded): ${JSON.stringify(state)}`)
    }
    await sleepImpl(pollIntervalMs)
    let pollRes
    let pollText
    try {
      pollRes = await fetchImpl(`${root}/generations/${taskId}`, {
        headers: { Authorization: `Bearer ${apiKey}`, Accept: 'application/json' },
      })
      pollText = await pollRes.text()
    } catch {
      continue
    }
    if (TRANSIENT_STATUS.has(pollRes.status)) continue
    let parsedPoll
    try {
      parsedPoll = JSON.parse(pollText)
    } catch {
      continue
    }
    if (!pollRes.ok) throw new Error(`Poll HTTP ${pollRes.status}: ${JSON.stringify(parsedPoll)}`)
    state = parsedPoll
    lastStatus = String(state.status || state?.data?.status || '').toLowerCase()
  }

  const err = new Error(
    `Timed out after ${Math.round(timeoutMs / 1000)}s waiting for Midjourney task ${taskId} (lastStatus=${lastStatus}). Poll GET ${root}/generations/${taskId} before retrying.`
  )
  err.name = 'TimeoutError'
  throw err
}

export async function saveImages(images, outPath, apiKey, baseUrl = BASE_URL, fetchImpl = fetch) {
  const saved = []
  const parsed = path.parse(outPath)
  for (let i = 0; i < images.length; i++) {
    const item = images[i]
    const target =
      images.length === 1 ? outPath : path.join(parsed.dir, `${parsed.name}_${i + 1}${parsed.ext || '.png'}`)
    if (item.b64_json) {
      fs.writeFileSync(target, Buffer.from(item.b64_json, 'base64'))
    } else if (item.url) {
      const res = await fetchImpl(item.url, { headers: buildDownloadHeaders(item.url, apiKey, baseUrl) })
      if (!res.ok) throw new Error(`Download failed HTTP ${res.status} for ${item.url}`)
      fs.writeFileSync(target, Buffer.from(await res.arrayBuffer()))
    }
    saved.push(target)
  }
  return saved
}

if (import.meta.url === `file://${process.argv[1]?.replace(/\\/g, '/')}` || process.argv[1]?.endsWith('midjourney.mjs')) {
  const args = process.argv.slice(2)
  const get = (flag, fallback = '') => {
    const i = args.indexOf(flag)
    return i >= 0 && i + 1 < args.length ? args[i + 1] : fallback
  }
  const prompt = get('--prompt')
  if (!prompt) {
    console.error('Usage: node midjourney.mjs --prompt "..." [--model midjourney-imagine-v9|midjourney-imagine-v8.2|midjourney-imagine-v7|midjourney-imagine] [--ratio 16:9] [--resolution 1K|2K] [--out out.png]')
    process.exit(1)
  }
  const result = await generateMidjourney({
    prompt,
    model: get('--model', 'midjourney-imagine-v9'),
    aspectRatio: get('--ratio', ''),
    resolution: get('--resolution', '1K'),
    image: get('--image', ''),
    idempotencyKey: get('--idempotency-key', '') || undefined,
  })
  const out = get('--out')
  if (out && result.images.length) {
    result.savedFiles = await saveImages(result.images, out, process.env.MODELPOP_API_KEY || '', BASE_URL)
  }
  const { raw: _raw, ...summary } = result
  console.log(JSON.stringify(summary, null, 2))
}
