// Pure view-model for the watch: no hm* APIs here, so it runs (and is tested) in Node too.
// Wire format (side service -> watch), kept small for BLE:
//   { t: generated_at, e: transport error | null,
//     s: [{ id, n: name, p: plan, ok, err, auth, at: fetched_at, s: [used, resetsAt, windowS] | null, w: [...] | null }] }

export const PAGES = 5 // home + 4 cards
export const STALE_S = 20 * 60 // older than this counts as stale even if the last fetch "worked"

export const COLORS = {
  white: 0xf5f5f7,
  dim: 0x8e8e93,
  track: 0x34343a,
  grey: 0x5a5a60,
  amber: 0xffb340,
  red: 0xff5a4f,
  dotOff: 0x4a4a50
}

export const SERVICES = {
  claude: { color: 0xd97757, mono: 'C' },
  codex: { color: 0x8c9bf2, mono: 'O' },
  gemini: { color: 0x4c8df6, mono: 'G' },
  grok: { color: 0xf0a23b, mono: 'X' }
}

// Zepp OS 1.0 has no alpha; blend a colour toward black instead of opacity.
export function dim(color, f) {
  const r = Math.round(((color >> 16) & 0xff) * f)
  const g = Math.round(((color >> 8) & 0xff) * f)
  const b = Math.round((color & 0xff) * f)
  return (r << 16) | (g << 8) | b
}

function win(w) {
  return w ? [w.used, w.resets_at == null ? null : w.resets_at, w.window_s] : null
}

// Collector snapshot -> wire format (used by the side service).
export function compact(snapshot, transportError) {
  const snap = snapshot || {}
  return {
    t: snap.generated_at || null,
    e: transportError || null,
    s: (snap.services || []).map((s) => ({
      id: s.id,
      n: s.name,
      p: s.plan || '',
      ok: !!s.ok,
      err: s.error || null,
      auth: !!s.auth,
      at: s.fetched_at || null,
      s: win(s.session),
      w: win(s.week)
    }))
  }
}

export function pctColor(used) {
  return used >= 95 ? COLORS.red : used >= 80 ? COLORS.amber : COLORS.white
}

export function fmtPct(used) {
  return Math.round(used) + '%'
}

export function fmtDuration(secs) {
  if (secs == null) return ''
  secs = Math.max(0, Math.round(secs))
  const d = Math.floor(secs / 86400)
  const h = Math.floor((secs % 86400) / 3600)
  const m = Math.floor((secs % 3600) / 60)
  if (d > 0) return h > 0 ? d + 'd ' + h + 'h' : d + 'd'
  if (h > 0) return m > 0 ? h + 'h ' + m + 'm' : h + 'h'
  return m + 'm'
}

export function fmtAge(secs) {
  if (secs == null) return '?'
  if (secs < 60) return 'now'
  if (secs < 3600) return Math.floor(secs / 60) + 'm'
  if (secs < 86400) return Math.floor(secs / 3600) + 'h'
  return Math.floor(secs / 86400) + 'd'
}

// Fraction of the window already elapsed (the white pace tick), or null if unknown.
export function pace(w, now) {
  if (!w || w[1] == null || !w[2]) return null
  const f = 1 - (w[1] - now) / w[2]
  return Math.max(0, Math.min(1, f))
}

// A window whose reset time has passed is really back at 0%.
function effective(w, now) {
  if (!w) return null
  if (w[1] != null && w[1] <= now) return [0, null, w[2]]
  return w
}

// The tightest limit decides the big number. Ties go to the session window (it resets sooner).
export function worst(svc, now) {
  const s = effective(svc.s, now)
  const w = effective(svc.w, now)
  if (s && (!w || s[0] >= w[0])) return { key: 's', w: s }
  if (w) return { key: 'w', w: w }
  return null
}

export function isStale(svc, now) {
  return !svc.ok || svc.at == null || now - svc.at > STALE_S
}

function resetText(w, now) {
  if (!w || w[1] == null) return 'not started'
  return fmtDuration(w[1] - now)
}

export function rowView(svc, now) {
  const meta = SERVICES[svc.id] || { color: COLORS.white, mono: '?' }
  const stale = isStale(svc, now)
  const top = worst(svc, now)
  const color = stale ? COLORS.grey : meta.color
  const bars = []
  const wins = svc.s ? [['s', svc.s], ['w', svc.w]] : [['w', svc.w]]
  for (const [key, w0] of wins) {
    const w = effective(w0, now)
    if (!w) continue
    bars.push({
      used: w[0],
      pace: stale ? null : pace(w, now),
      bright: !top || top.key === key,
      color
    })
  }
  let sub
  let subColor
  if (stale) {
    sub = svc.auth ? '⚠ sign in' : '⚠ ' + fmtAge(svc.at == null ? null : now - svc.at) + ' old'
    subColor = COLORS.amber
  } else if (top && top.w[0] >= 95) {
    sub = 'limit soon'
    subColor = COLORS.red
  } else {
    sub = top ? resetText(top.w, now) : ''
    subColor = COLORS.dim
  }
  return {
    id: svc.id,
    name: svc.n,
    mono: meta.mono,
    color: meta.color,
    stale,
    bars,
    pct: top ? fmtPct(top.w[0]) : '—',
    pctColor: stale ? COLORS.dim : top ? pctColor(top.w[0]) : COLORS.dim,
    sub,
    subColor
  }
}

export function cardView(svc, now) {
  const meta = SERVICES[svc.id] || { color: COLORS.white, mono: '?' }
  const stale = isStale(svc, now)
  const blocks = []
  if (svc.s) blocks.push(['Session', svc.s])
  if (svc.w) blocks.push(['Week', svc.w])
  return {
    name: svc.n,
    plan: svc.p,
    mono: meta.mono,
    color: meta.color,
    stale,
    note: stale ? (svc.auth ? '⚠ sign-in needed on Mac' : '⚠ data ' + fmtAge(svc.at == null ? null : now - svc.at) + ' old') : !svc.s ? 'weekly limit only' : '',
    blocks: blocks.map(([label, w0]) => {
      const w = effective(w0, now)
      return {
        label,
        used: w[0],
        pct: fmtPct(w[0]),
        pctColor: stale ? COLORS.dim : pctColor(w[0]),
        reset: resetText(w, now),
        pace: stale ? null : pace(w, now)
      }
    })
  }
}

export function footerText(data, now) {
  if (!data) return 'waiting for phone…'
  if (data.e) return '⚠ ' + data.e
  if (!data.t) return ''
  const age = now - data.t
  return age < 60 ? 'updated just now' : 'updated ' + fmtAge(age) + ' ago'
}

export function stepPage(index, delta) {
  return (((index + delta) % PAGES) + PAGES) % PAGES
}

// Crown: accumulate degrees, emit one page step per `threshold` degrees. Clockwise (negative) = next.
export function makeSpinAccumulator(threshold) {
  let acc = 0
  return function (degree) {
    acc += degree
    let steps = 0
    while (acc <= -threshold) {
      acc += threshold
      steps += 1
    }
    while (acc >= threshold) {
      acc -= threshold
      steps -= 1
    }
    return steps
  }
}
