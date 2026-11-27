import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  COLORS, compact, cardView, dim, fmtAge, fmtDuration, footerText, makeSpinAccumulator, pace,
  rowView, stepPage, worst
} from '../utils/model.js'

const NOW = 1_795_731_000

const snapshot = {
  v: 1, generated_at: NOW - 30,
  services: [
    { id: 'claude', name: 'Claude', plan: 'Pro', ok: true, error: null, auth: false, fetched_at: NOW - 30,
      session: { used: 64, resets_at: NOW + 4 * 3600 + 39 * 60, window_s: 18000 },
      week: { used: 25, resets_at: NOW + 10 * 3600, window_s: 604800 } },
    { id: 'grok', name: 'Grok', plan: 'X Premium+', ok: false, error: 'cookie expired', auth: true,
      fetched_at: NOW - 7200, session: null, week: { used: 26.3, resets_at: NOW + 3 * 86400, window_s: 604800 } }
  ]
}

test('compact keeps only what the watch needs', () => {
  const c = compact(snapshot)
  assert.equal(c.t, NOW - 30)
  assert.deepEqual(c.s[0].s, [64, NOW + 4 * 3600 + 39 * 60, 18000])
  assert.equal(c.s[1].s, null)
  assert.equal(c.s[1].auth, true)
  assert.equal(compact(null, 'phone offline').e, 'phone offline')
})

test('durations and ages', () => {
  assert.equal(fmtDuration(4 * 3600 + 39 * 60), '4h 39m')
  assert.equal(fmtDuration(12 * 60 + 5), '12m')
  assert.equal(fmtDuration(6 * 86400 + 9 * 3600), '6d 9h')
  assert.equal(fmtDuration(3 * 86400), '3d')
  assert.equal(fmtDuration(-5), '0m')
  assert.equal(fmtAge(30), 'now')
  assert.equal(fmtAge(7200), '2h')
})

test('pace is the elapsed fraction of the window', () => {
  assert.equal(pace([10, NOW + 9000, 18000], NOW), 0.5)
  assert.equal(pace([10, null, 18000], NOW), null)
  assert.equal(pace([10, NOW + 999999, 18000], NOW), 0)
})

test('worst picks the tightest window, and expired windows count as 0', () => {
  const svc = compact(snapshot).s[0]
  assert.equal(worst(svc, NOW).key, 's')
  const expired = { ...svc, s: [90, NOW - 1, 18000] }
  assert.equal(worst(expired, NOW).key, 'w')
})

test('row: normal, amber, red and stale states', () => {
  const [claude, grok] = compact(snapshot).s
  const r = rowView(claude, NOW)
  assert.equal(r.pct, '64%')
  assert.equal(r.sub, '4h 39m')
  assert.equal(r.bars.length, 2)
  assert.equal(r.bars[0].bright, true)
  assert.equal(r.bars[1].bright, false)

  assert.equal(rowView({ ...claude, s: [86, NOW + 100, 18000] }, NOW).pctColor, COLORS.amber)
  const red = rowView({ ...claude, s: [97, NOW + 100, 18000] }, NOW)
  assert.equal(red.pctColor, COLORS.red)
  assert.equal(red.sub, 'limit soon')

  const g = rowView(grok, NOW)
  assert.equal(g.stale, true)
  assert.equal(g.sub, '⚠ sign in')
  assert.equal(g.bars.length, 1)
  assert.equal(g.bars[0].pace, null)
  assert.equal(rowView({ ...grok, auth: false }, NOW).sub, '⚠ 2h old')
})

test('a row goes stale when data is old even if the last fetch said ok', () => {
  const claude = compact(snapshot).s[0]
  assert.equal(rowView({ ...claude, at: NOW - 3600 }, NOW).stale, true)
})

test('card view', () => {
  const [claude, grok] = compact(snapshot).s
  const c = cardView(claude, NOW)
  assert.deepEqual(c.blocks.map((b) => b.label), ['Session', 'Week'])
  assert.equal(c.note, '')
  const g = cardView({ ...grok, ok: true, auth: false, at: NOW }, NOW)
  assert.equal(g.blocks.length, 1)
  assert.equal(g.note, 'weekly limit only')
})

test('footer', () => {
  assert.equal(footerText(null, NOW), 'waiting for phone…')
  assert.equal(footerText({ t: NOW - 10 }, NOW), 'updated just now')
  assert.equal(footerText({ t: NOW - 180 }, NOW), 'updated 3m ago')
  assert.equal(footerText({ t: NOW, e: 'Mac unreachable' }, NOW), '⚠ Mac unreachable')
})

test('paging wraps both ways', () => {
  assert.equal(stepPage(4, 1), 0)
  assert.equal(stepPage(0, -1), 4)
})

test('spin accumulator: clockwise (negative) steps forward', () => {
  const spin = makeSpinAccumulator(30)
  assert.equal(spin(-10), 0)
  assert.equal(spin(-25), 1)
  assert.equal(spin(70), -2)
})

test('dim blends toward black', () => {
  assert.equal(dim(0xffffff, 0.5), 0x808080)
  assert.equal(dim(0xd97757, 0.2), 0x2b1811)
})
