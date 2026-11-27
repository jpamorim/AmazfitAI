// Settings App (shown in the Zepp phone app): where the collector lives and its shared key.
AppSettingsPage({
  build(props) {
    const store = props.settingsStorage
    const field = (label, key, placeholder) =>
      View({ style: { marginBottom: '16px' } }, [
        TextInput({
          label,
          placeholder,
          value: store.getItem(key) || '',
          subStyle: { color: '#333', fontSize: '14px' },
          onChange: (val) => store.setItem(key, (val || '').trim())
        })
      ])
    return View({ style: { padding: '12px 20px' } }, [
      Text({ paragraph: true, style: { fontSize: '13px', color: '#666', marginBottom: '12px' } },
        'Leave blank to use the URL and key from .env baked in at build time. Otherwise enter the collector\'s Tailscale URL, e.g. https://my-mac.tailnet.ts.net:8787, and the key from `python3 -m collector key`.'),
      field('Collector URL', 'collectorUrl', 'https://my-mac.tailnet.ts.net:8787'),
      field('Key', 'collectorKey', 'shared key')
    ])
  }
})
