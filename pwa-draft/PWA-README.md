# PWA draft — installable home-screen app for the Govee LAN Bridge

Prepared 2026-10-23 for Michael's "native app on Android or iOS?" question.
Nothing here is wired in yet — these files sit in `pwa-draft/` until he picks the path.
No bridge code was touched; the pending MacBook redeploy of the current zip is unaffected.

## The honest framing (from the main-chat answer)

- Native iOS won't work for this app: iOS suspends apps ~30 s after the screen
  locks, which freezes the scene engine — the soul of the app.
- Native Android is buildable but wouldn't run on his iPhone.
- The pragmatic path: desktop stays the server (scenes keep running regardless
  of the phone), and the iPhone gets a home-screen app. That is this draft.

## Zero-effort version (works today, no files needed)

Open the bridge URL in Safari on the iPhone → Share → Add to Home Screen.
It is just a bookmark, but it launches fullscreen-ish and it works immediately.

## This draft (the upgrade)

Copy these two files into `static/` (Flask already serves `static/` at the URL
root — `static_url_path=""` in bridge.py, so no bridge.py changes are needed):

- `manifest.webmanifest` — app name, icons (reuses the existing 512×512
  `favicon.png` and 180×180 `apple-touch-icon.png`), standalone display,
  portrait orientation, the bridge's dark theme colours.
- `sw.js` — service worker: cache-first for the app shell, network-only for
  `/api/*` (device state is never served stale). Bump `SHELL_CACHE` whenever
  `index.html` changes.

Then add to `<head>` in `static/index.html`:

```html
<link rel="manifest" href="/manifest.webmanifest">
<meta name="theme-color" content="#7c5cff">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Govee Hue">
```

And register the worker just before `</body>`:

```html
<script>
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(console.warn);
}
</script>
```

## The one real caveat (iOS)

A service worker and true PWA install need a secure context. Plain
`http://<tailscale-ip>:8055` is fine on the LAN and over Tailscale for the
bookmark version, but iOS will not offer Add-to-Home-Screen install or offline
cache without HTTPS — e.g. Tailscale HTTPS certs / `tailscale serve` in front
of the bridge. Android has the same secure-context requirement outside
localhost. Scenes and effects run on the desktop either way, untouched.

## When he says the word

1. Copy the two files into `static/`, apply the head/body snippets.
2. Restart the bridge, open the bridge URL in iPhone Safari → Share →
   Add to Home Screen.
3. Done — no rebuild, no App Store, no entitlements.
