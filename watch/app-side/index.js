// Side service (runs inside the Zepp phone app). Fetches the collector snapshot from the Mac and
// hands the watch a compact copy. Provider tokens never come here: only usage percentages.
import { MessageBuilder } from '../shared/message'
import { compact } from '../utils/model'
import { DEFAULT_URL, DEFAULT_KEY } from './config'

const messageBuilder = new MessageBuilder()

let last = null // last good snapshot, so the watch still gets data while the Mac is unreachable

function config() {
  const url = (settings.settingsStorage.getItem('collectorUrl') || DEFAULT_URL || '').trim().replace(/\/+$/, '')
  const key = (settings.settingsStorage.getItem('collectorKey') || DEFAULT_KEY || '').trim()
  return { url, key }
}

async function callCollector(path, method) {
  const { url, key } = config()
  if (!url) throw new Error('set collector URL')
  const res = await fetch({
    url: url + path,
    method,
    headers: { 'X-Watch-Key': key, Accept: 'application/json' }
  })
  if (res.status === 401) throw new Error('wrong key')
  if (res.status && res.status >= 400) throw new Error('Mac HTTP ' + res.status)
  return typeof res.body === 'string' ? JSON.parse(res.body) : res.body
}

async function handle(ctx, method) {
  try {
    const snap = method === 'REFRESH'
      ? await callCollector('/refresh', 'POST')
      : await callCollector('/usage.json', 'GET')
    last = snap
    ctx.response({ data: { usage: compact(snap) } })
  } catch (e) {
    const msg = (e && e.message ? e.message : 'Mac unreachable').slice(0, 24)
    ctx.response({ data: { usage: compact(last, msg) } })
  }
}

AppSideService({
  onInit() {
    messageBuilder.listen(() => {})
    messageBuilder.on('request', (ctx) => {
      const req = messageBuilder.buf2Json(ctx.request.payload)
      if (req.method === 'USAGE' || req.method === 'REFRESH') return handle(ctx, req.method)
    })
  },
  onRun() {},
  onDestroy() {}
})
