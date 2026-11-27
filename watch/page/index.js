// GTR 3 (454x454, round). Home = overview of four services (design A); crown pages through one
// detail card per service (design E).
import { readFileSync, writeFileSync } from '../shared/fs'
import {
  COLORS, PAGES, cardView, dim, footerText, makeSpinAccumulator, rowView, stepPage
} from '../utils/model'

const logger = DeviceRuntimeCore.HmLogger.getLogger('amazfitai')
const { messageBuilder } = getApp()._options.globalData

const CACHE_FILE = 'usage_cache.json'
const TICK_MS = 30 * 1000 // re-render countdowns
const POLL_EVERY_TICKS = 1 // ask the phone every 30 s
const IDLE_HOME_S = 30
const SPIN_STEP_DEG = 15 // TODO tune on the real crown
const C = 227

const nowS = () => Math.floor(Date.now() / 1000)

function polar(r, deg) {
  const a = ((deg - 90) * Math.PI) / 180
  return [C + r * Math.cos(a), C + r * Math.sin(a)]
}

Page({
  state: {
    page: 0,
    data: null,
    widgets: [],
    timer: null,
    ticks: 0,
    lastInput: 0,
    busy: false,
    spin: null
  },

  onInit() {
    this.state.spin = makeSpinAccumulator(SPIN_STEP_DEG)
    this.state.lastInput = nowS()
    try {
      const raw = readFileSync(CACHE_FILE)
      if (raw) this.state.data = JSON.parse(raw)
    } catch (e) {
      logger.log('no cache')
    }
    // Docked display: keep the screen on and come back to this page after it sleeps.
    hmSetting.setBrightScreen(2147483)
    hmApp.setScreenKeep(true)
    this.registerInput()
  },

  build() {
    this.render()
    this.poll()
    this.state.timer = timer.createTimer(TICK_MS, TICK_MS, () => this.tick(), {})
  },

  onDestroy() {
    if (this.state.timer) timer.stopTimer(this.state.timer)
    hmApp.unregisterSpinEvent && hmApp.unregisterSpinEvent()
    hmApp.unregisterKeyEvent()
    hmApp.unregisterGestureEvent()
    hmSetting.setBrightScreenCancel()
  },

  // ---- input ------------------------------------------------------------------------------------
  registerInput() {
    if (hmApp.registerSpinEvent) {
      hmApp.registerSpinEvent((key, degree) => {
        const steps = this.state.spin(degree)
        if (steps !== 0) this.go(stepPage(this.state.page, steps))
        return true
      })
    }
    hmApp.registerKeyEvent((key, action) => {
      if (key === hmApp.key.HOME && action === hmApp.action.CLICK) {
        this.state.lastInput = nowS()
        if (this.state.page === 0) this.refresh()
        else this.go(0)
        return true
      }
      // Swallow the matching press/release so the system doesn't act on the crown click,
      // but let long-press through so the app can still be left from the crown.
      if (key === hmApp.key.HOME && action !== hmApp.action.LONG_PRESS) return true
      return false
    })
    hmApp.registerGestureEvent((ev) => {
      if (ev === hmApp.gesture.UP) {
        this.go(stepPage(this.state.page, 1))
        return true
      }
      if (ev === hmApp.gesture.DOWN) {
        this.go(stepPage(this.state.page, -1))
        return true
      }
      return false // RIGHT keeps its default: leave the app
    })
  },

  go(page) {
    this.state.lastInput = nowS()
    if (page === this.state.page) return
    this.state.page = page
    this.render()
  },

  // ---- data -------------------------------------------------------------------------------------
  tick() {
    this.state.ticks += 1
    if (this.state.page !== 0 && nowS() - this.state.lastInput > IDLE_HOME_S) this.state.page = 0
    if (this.state.ticks % POLL_EVERY_TICKS === 0) this.poll()
    else this.render()
  },

  poll() {
    this.ask('USAGE')
  },

  refresh() {
    this.ask('REFRESH')
  },

  ask(method) {
    if (this.state.busy) return
    this.state.busy = true
    messageBuilder
      .request({ method }, { timeout: method === 'REFRESH' ? 90000 : 30000 })
      .then((res) => {
        this.state.busy = false
        if (res && res.usage) {
          this.state.data = res.usage
          try {
            writeFileSync(CACHE_FILE, JSON.stringify(res.usage))
          } catch (e) {
            logger.log('cache write failed')
          }
        }
        this.render()
      })
      .catch(() => {
        this.state.busy = false
        if (this.state.data) this.state.data = { ...this.state.data, e: 'phone not reachable' }
        this.render()
      })
  },

  // ---- drawing ----------------------------------------------------------------------------------
  w(type, opts) {
    const widget = hmUI.createWidget(type, opts)
    this.state.widgets.push(widget)
    return widget
  },

  clear() {
    for (const widget of this.state.widgets) hmUI.deleteWidget(widget)
    this.state.widgets = []
  },

  text(x, y, w, h, size, text, color, align) {
    return this.w(hmUI.widget.TEXT, {
      x, y, w, h,
      text,
      text_size: size,
      color,
      align_h: align || hmUI.align.LEFT,
      align_v: hmUI.align.CENTER_V,
      text_style: hmUI.text_style.NONE
    })
  },

  rect(x, y, w, h, color, radius) {
    return this.w(hmUI.widget.FILL_RECT, { x: Math.round(x), y: Math.round(y), w: Math.max(1, Math.round(w)), h, radius: radius || 0, color })
  },

  bar(x, y, w, h, used, pace, color) {
    this.rect(x, y, w, h, COLORS.track, h / 2)
    this.rect(x, y, Math.max(h, (w * used) / 100), h, color, h / 2)
    if (pace != null) this.rect(x + w * pace - 1.5, y - 4, 3, h + 8, COLORS.white, 1)
  },

  badge(cx, cy, r, mono, color, grey) {
    this.rect(cx - r, cy - r, 2 * r, 2 * r, dim(grey ? 0x555555 : color, 0.25), r)
    this.text(cx - r, cy - r, 2 * r, 2 * r, Math.round(r * 1.05), mono, grey ? COLORS.dim : color, hmUI.align.CENTER_H)
  },

  dots(active) {
    for (let i = 0; i < PAGES; i++) {
      const [x, y] = polar(214, 42 + i * 9)
      const r = i === active ? 6.5 : 4.5
      this.rect(x - r, y - r, 2 * r, 2 * r, i === active ? COLORS.white : COLORS.dotOff, r)
    }
  },

  render() {
    this.clear()
    const now = nowS()
    const services = (this.state.data && this.state.data.s) || []
    if (this.state.page === 0 || !services[this.state.page - 1]) this.renderHome(services, now)
    else this.renderCard(services[this.state.page - 1], now)
    this.dots(this.state.page)
  },

  renderHome(services, now) {
    const CENTER = hmUI.align.CENTER_H
    this.text(0, 60, 454, 28, 20, 'AI USAGE', COLORS.dim, CENTER)
    services.slice(0, 4).forEach((svc, i) => {
      const y = 92 + i * 74
      const r = rowView(svc, now)
      this.badge(66, y + 26, 21, r.mono, r.color, r.stale)
      this.text(98, y - 6, 200, 32, 26, r.name, r.stale ? COLORS.dim : COLORS.white)
      r.bars.forEach((b, j) => {
        const by = r.bars.length > 1 ? y + 32 + j * 20 : y + 40
        this.bar(98, by, 196, 12, b.used, b.pace, b.bright ? b.color : dim(b.color, 0.45))
      })
      this.text(296, y + 2, 96, 44, 36, r.pct, r.pctColor, hmUI.align.RIGHT)
      this.text(250, y + 46, 142, 24, 18, r.sub, r.subColor, hmUI.align.RIGHT)
      // Tap target over the whole row -> open its card.
      const hit = this.text(40, y - 4, 360, 72, 18, '', COLORS.dim)
      hit.addEventListener && hit.addEventListener(hmUI.event.CLICK_UP, () => this.go(i + 1))
    })
    this.text(60, 392, 334, 26, 18, footerText(this.state.data, now), COLORS.dim, CENTER)
  },

  renderCard(svc, now) {
    const v = cardView(svc, now)
    this.badge(112, 112, 28, v.mono, v.color, v.stale)
    this.text(152, 92, 200, 42, 34, v.name, v.stale ? COLORS.dim : COLORS.white)
    if (v.plan) {
      const pw = v.plan.length * 12 + 28
      const px0 = Math.min(152 + v.name.length * 20 + 12, 402 - pw)
      this.rect(px0, 94, pw, 36, dim(v.color, 0.25), 18)
      this.text(px0, 94, pw, 36, 20, v.plan, v.color, hmUI.align.CENTER_H)
    }
    const y0 = v.blocks.length > 1 ? 182 : 212
    v.blocks.forEach((b, j) => {
      const y = y0 + j * 104
      this.text(72, y - 24, 180, 32, 26, b.label, COLORS.white)
      this.text(72, y + 6, 180, 24, 18, b.reset, COLORS.dim)
      this.text(244, y - 32, 140, 54, 44, b.pct, b.pctColor, hmUI.align.RIGHT)
      this.bar(72, y + 44, 312, 18, b.used, b.pace, v.stale ? COLORS.grey : v.color)
    })
    if (v.note) {
      const ny = v.blocks.length > 1 ? 352 : 318
      this.text(60, ny, 334, 24, 18, v.note, v.stale ? COLORS.amber : COLORS.dim, hmUI.align.CENTER_H)
    }
    this.text(60, 392, 334, 26, 18, 'press crown ← home', COLORS.dim, hmUI.align.CENTER_H)
  }
})
