"""Date, time and weather bar — a slim, translucent desktop widget (pywebview).

One frameless, always-on-top, transparent window laid out like your screenshot:

    Wed, Oct 15, 2025  |  10:24 AM  |  [icon]  22°   Partly cloudy
                                              Nairobi

The weather sits flush in the same bar (it does not pop out as a raised card).

Weather comes from Open-Meteo (https://open-meteo.com): free, no API key. It is
refreshed every WEATHER_REFRESH_SECONDS, or immediately when you click the
weather area. The date and time are the computer's local time and tick
in the page itself.

Change LOCATION_NAME / LATITUDE / LONGITUDE / UNITS below for your city.

Window transparency relies on pywebview's `transparent=True` (macOS WKWebView).
If you get a solid box instead, set TRANSPARENT = False.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

import webview

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
LOCATION_NAME = "Nairobi"
LATITUDE = -1.2921
LONGITUDE = 36.8219
UNITS = "celsius"                 # "celsius" or "fahrenheit"
WEATHER_REFRESH_SECONDS = 15 * 60

LOCALE = "en-US"                  # date/time formatting
HOUR12 = True                     # False for a 24-hour clock

WINDOW_WIDTH = 560
WINDOW_HEIGHT = 92
TRANSPARENT = True                # set False if the window shows a solid box
FALLBACK_BG = "#05070d"           # used only when TRANSPARENT is False


# ---------------------------------------------------------------------------
# Weather (Open-Meteo)
# ---------------------------------------------------------------------------
def parse_weather(data: Dict[str, Any]) -> Dict[str, Any]:
    """Turn an Open-Meteo response into the small payload the page uses."""
    cur = data["current"]
    daily = data.get("daily") or {}
    highs = daily.get("temperature_2m_max") or [None]
    lows = daily.get("temperature_2m_min") or [None]
    return {
        "ok": True,
        "temp": round(cur["temperature_2m"]),
        "code": int(cur["weather_code"]),
        "is_day": bool(cur.get("is_day", 1)),
        "high": None if highs[0] is None else round(highs[0]),
        "low": None if lows[0] is None else round(lows[0]),
        "loc": LOCATION_NAME,
        "updated": time.strftime("%H:%M"),
    }


def fetch_weather() -> Dict[str, Any]:
    query = urllib.parse.urlencode(
        {
            "latitude": LATITUDE,
            "longitude": LONGITUDE,
            "current": "temperature_2m,weather_code,is_day",
            "daily": "temperature_2m_max,temperature_2m_min",
            "temperature_unit": UNITS,
            "timezone": "auto",
            "forecast_days": 1,
        }
    )
    request = urllib.request.Request(
        f"https://api.open-meteo.com/v1/forecast?{query}",
        headers={"Accept": "application/json", "User-Agent": "clock-weather-widget"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        return parse_weather(data)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: transparent; color: #e8f0ff;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
  overflow: hidden; user-select: none; -webkit-user-select: none;
}
#bar {
  position: absolute; inset: 10px; display: flex; align-items: center;
  border-radius: 22px;
  background: linear-gradient(90deg, rgba(9,20,46,.62) 0%, rgba(11,28,62,.52) 60%, rgba(14,34,74,.50) 100%);
  border: 1px solid rgba(90,160,255,.36);
  box-shadow: 0 0 22px rgba(40,110,255,.16), inset 0 0 26px rgba(60,130,255,.07);
  -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px);
}
.drag { display: flex; align-items: center; height: 100%; }
.cell { padding: 0 22px; white-space: nowrap; }
#date { font-size: 14px; color: #dbe8ff; }
#time { font-size: 21px; font-weight: 500; letter-spacing: .01em; color: #f2f7ff; font-variant-numeric: tabular-nums; }
.div {
  flex: none; width: 1px; height: 36px;
  background: linear-gradient(180deg, rgba(140,190,255,0), rgba(140,190,255,.5), rgba(140,190,255,0));
}

/* weather: same level as the rest of the bar — no raised card */
#wx {
  flex: 1; min-width: 0; height: 100%; display: flex; align-items: center; gap: 14px;
  padding: 0 22px 0 20px; cursor: pointer; transition: opacity .3s;
}
#wx:hover #temp { color: #ffffff; }
#wx.stale { opacity: .6; }
#icon { flex: none; width: 52px; height: 52px; }
#icon svg { width: 100%; height: 100%; overflow: visible; }
#wtext { min-width: 0; line-height: 1.22; }
#trow { display: flex; align-items: baseline; gap: 8px; }
#temp { font-size: 25px; font-weight: 400; color: #f2f7ff; font-variant-numeric: tabular-nums; transition: color .2s; }
#hl { font-size: 10.5px; color: #8fa6cc; font-variant-numeric: tabular-nums; }
#cond { font-size: 12.5px; color: #cfe0ff; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#loc  { font-size: 12.5px; color: #9db4d9; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

#close {
  position: absolute; top: 5px; right: 8px; width: 18px; height: 18px; padding: 0;
  font-size: 9px; border-radius: 5px; cursor: pointer; opacity: 0; transition: opacity .2s;
  color: #9fb4d8; background: rgba(8,16,36,.75); border: 1px solid rgba(120,170,255,.3);
}
#bar:hover #close { opacity: 1; }
#close:hover { color: #fff; background: rgba(248,113,113,.45); }

/* gentle icon motion */
.spin { transform-box: view-box; animation: spin 28s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.float { animation: float 6s ease-in-out infinite; }
@keyframes float { 50% { transform: translateY(-1.5px); } }
.fall { animation: fall 1.1s linear infinite; }
@keyframes fall { 0% { transform: translateY(-3px); opacity: 0; } 30% { opacity: 1; } 100% { transform: translateY(5px); opacity: 0; } }
.twinkle { animation: tw 2.4s ease-in-out infinite; }
@keyframes tw { 50% { opacity: .25; } }
</style></head>
<body>
<div id="bar">
  <div class="drag pywebview-drag-region">
    <div class="cell" id="date">–</div>
  </div>
  <div class="div"></div>
  <div class="drag pywebview-drag-region">
    <div class="cell" id="time">–</div>
  </div>
  <div class="div"></div>

  <div id="wx" onclick="pywebview.api.refresh_weather()" title="Click to refresh">
    <div id="icon"></div>
    <div id="wtext">
      <div id="trow"><span id="temp">–°</span><span id="hl"></span></div>
      <div id="cond">Loading weather…</div>
      <div id="loc"></div>
    </div>
  </div>
  <button id="close" onclick="pywebview.api.close()" title="Close"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
</div>

<script>
const $ = (id) => document.getElementById(id);
const LOCALE = '__LOCALE__', HOUR12 = __HOUR12__;

// ---- Date & time (local clock, updated in the page) -------------------------
function tick() {
  const now = new Date();
  $('date').textContent = now.toLocaleDateString(LOCALE, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
  $('time').textContent = now.toLocaleTimeString(LOCALE, { hour: 'numeric', minute: '2-digit', hour12: HOUR12 });
}
tick();
setInterval(tick, 1000);

// ---- Weather codes (WMO) -> label + icon kind --------------------------------
const WMO = {
  0: ['Clear sky', 'clear'], 1: ['Mostly clear', 'clear'], 2: ['Partly cloudy', 'partly'], 3: ['Overcast', 'cloud'],
  45: ['Fog', 'fog'], 48: ['Rime fog', 'fog'],
  51: ['Light drizzle', 'drizzle'], 53: ['Drizzle', 'drizzle'], 55: ['Heavy drizzle', 'drizzle'],
  56: ['Freezing drizzle', 'drizzle'], 57: ['Freezing drizzle', 'drizzle'],
  61: ['Light rain', 'rain'], 63: ['Rain', 'rain'], 65: ['Heavy rain', 'rain'],
  66: ['Freezing rain', 'rain'], 67: ['Freezing rain', 'rain'],
  71: ['Light snow', 'snow'], 73: ['Snow', 'snow'], 75: ['Heavy snow', 'snow'], 77: ['Snow grains', 'snow'],
  80: ['Light showers', 'rain'], 81: ['Showers', 'rain'], 82: ['Heavy showers', 'rain'],
  85: ['Snow showers', 'snow'], 86: ['Heavy snow showers', 'snow'],
  95: ['Thunderstorm', 'storm'], 96: ['Thunderstorm, hail', 'storm'], 99: ['Thunderstorm, hail', 'storm'],
};

// ---- Icons (inline SVG, 64x64) -------------------------------------------------
const DEFS =
  '<defs>' +
  '<radialGradient id="sg" cx="40%" cy="38%" r="70%"><stop offset="0" stop-color="#ffe27a"/><stop offset="1" stop-color="#ffa62b"/></radialGradient>' +
  '<linearGradient id="mg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f4f7ff"/><stop offset="1" stop-color="#b6c6e8"/></linearGradient>' +
  '<linearGradient id="cg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#a9c7ee"/></linearGradient>' +
  '<linearGradient id="dg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a7b4cc"/><stop offset="1" stop-color="#5f6d88"/></linearGradient>' +
  '</defs>';

function sun(cx, cy, r, rays) {
  let s = '';
  if (rays) {
    s += '<g class="spin" style="transform-origin:' + cx + 'px ' + cy + 'px">';
    for (let i = 0; i < 8; i++) {
      const a = i * Math.PI / 4, r1 = r + 4, r2 = r + 9;
      s += '<line x1="' + (cx + Math.cos(a) * r1).toFixed(1) + '" y1="' + (cy + Math.sin(a) * r1).toFixed(1) +
           '" x2="' + (cx + Math.cos(a) * r2).toFixed(1) + '" y2="' + (cy + Math.sin(a) * r2).toFixed(1) +
           '" stroke="#ffc94d" stroke-width="2.6" stroke-linecap="round"/>';
    }
    s += '</g>';
  }
  return s + '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="url(#sg)"/>';
}
function moon(cx, cy, r) {
  return '<mask id="mm"><rect width="64" height="64" fill="#fff"/><circle cx="' + (cx + r * 0.55) + '" cy="' + (cy - r * 0.4) +
         '" r="' + (r * 0.85) + '" fill="#000"/></mask>' +
         '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="url(#mg)" mask="url(#mm)"/>';
}
function stars() {
  return '<g fill="#dfe9ff"><circle class="twinkle" cx="48" cy="16" r="1.6"/>' +
         '<circle class="twinkle" style="animation-delay:.8s" cx="54" cy="30" r="1.2"/>' +
         '<circle class="twinkle" style="animation-delay:1.5s" cx="40" cy="10" r="1.1"/></g>';
}
function cloud(dx, dy, s, grad) {
  return '<g class="float" transform="translate(' + dx + ',' + dy + ') scale(' + s + ')" fill="url(#' + (grad || 'cg') + ')">' +
         '<circle cx="24" cy="40" r="10"/><circle cx="36" cy="33" r="13"/><circle cx="47" cy="41" r="9"/>' +
         '<rect x="24" y="40" width="23" height="10" rx="5"/></g>';
}
function drops(n, color, len) {
  let s = '';
  const xs = [26, 35, 44];
  for (let i = 0; i < n; i++) {
    s += '<line class="fall" style="animation-delay:' + (i * 0.35) + 's" x1="' + xs[i] + '" y1="53" x2="' + (xs[i] - 2) +
         '" y2="' + (53 + len) + '" stroke="' + color + '" stroke-width="2.4" stroke-linecap="round"/>';
  }
  return s;
}

function iconSVG(kind, day) {
  let body;
  switch (kind) {
    case 'clear':
      body = day ? sun(32, 32, 12, true) : moon(30, 32, 14) + stars();
      break;
    case 'partly':
      body = (day ? sun(24, 24, 10, true) : moon(22, 24, 11) + stars()) + cloud(4, 4, 1, 'cg');
      break;
    case 'cloud':
      body = cloud(-6, -8, 0.85, 'dg') + cloud(4, 2, 1, 'cg');
      break;
    case 'fog':
      body = cloud(0, -6, 1, 'cg') +
             '<g stroke="#bcd0ee" stroke-width="2.6" stroke-linecap="round"><line x1="18" y1="48" x2="46" y2="48"/><line x1="22" y1="54" x2="50" y2="54"/></g>';
      break;
    case 'drizzle':
      body = cloud(0, -6, 1, 'cg') + drops(3, '#7cc0ff', 5);
      break;
    case 'rain':
      body = cloud(0, -8, 1, 'dg') + drops(3, '#59b0ff', 8);
      break;
    case 'snow':
      body = cloud(0, -8, 1, 'cg') +
             '<g fill="#eaf4ff"><circle class="fall" cx="27" cy="55" r="2"/><circle class="fall" style="animation-delay:.4s" cx="36" cy="57" r="2"/><circle class="fall" style="animation-delay:.8s" cx="45" cy="55" r="2"/></g>';
      break;
    case 'storm':
      body = cloud(0, -8, 1, 'dg') +
             '<polygon points="34,44 26,57 33,57 30,66 42,51 35,51 39,44" fill="#ffd54a"/>';
      break;
    default:
      body = cloud(0, 0, 1, 'cg');
  }
  return '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">' + DEFS + body + '</svg>';
}

// ---- Weather display -----------------------------------------------------------
let haveData = false;
function setWeather(w) {
  const box = $('wx');
  if (!w || !w.ok) {
    if (haveData) { box.classList.add('stale'); return; }      // keep last good reading, dimmed
    $('cond').textContent = 'Weather unavailable';
    $('loc').textContent = (w && w.error) ? 'check your connection' : '';
    $('icon').innerHTML = iconSVG('cloud', true);
    return;
  }
  haveData = true;
  box.classList.remove('stale');
  const info = WMO[w.code] || ['—', 'cloud'];
  $('temp').textContent = w.temp + '°';
  $('hl').textContent = (w.high !== null && w.low !== null) ? 'H ' + w.high + '°  L ' + w.low + '°' : '';
  $('cond').textContent = info[0];
  $('loc').textContent = w.loc;
  $('icon').innerHTML = iconSVG(info[1], w.is_day);
}
</script>
</body></html>
"""


# ---------------------------------------------------------------------------
# API exposed to the page
# ---------------------------------------------------------------------------
class Api:
    def close(self) -> None:
        stop_event.set()
        refresh_event.set()
        if window is not None:
            window.destroy()

    def refresh_weather(self) -> None:
        refresh_event.set()


window: Optional[webview.Window] = None
stop_event = threading.Event()
refresh_event = threading.Event()  # set by clicking the weather area


def weather_loop() -> None:
    while not stop_event.is_set():
        refresh_event.clear()
        payload = fetch_weather()
        if payload.get("ok"):
            print(f"[weather] {payload['temp']}° code {payload['code']} at {payload['updated']}", flush=True)
        else:
            print(f"[weather] {payload.get('error')}", flush=True)
        if window is not None:
            try:
                window.evaluate_js(f"setWeather({json.dumps(payload)})")
            except Exception:  # noqa: BLE001 — window closed
                break
        # On failure, retry sooner than the normal interval.
        wait = WEATHER_REFRESH_SECONDS if payload.get("ok") else 60
        refresh_event.wait(wait)


def main() -> None:
    global window
    page = PAGE.replace("__LOCALE__", LOCALE).replace("__HOUR12__", "true" if HOUR12 else "false")

    kwargs: Dict[str, Any] = {}
    if TRANSPARENT:
        kwargs["transparent"] = True
    else:
        kwargs["background_color"] = FALLBACK_BG

    window = webview.create_window(
        "Clock & Weather",
        html=page,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,
        easy_drag=False,  # drag via the .pywebview-drag-region date/time cells
        on_top=True,
        resizable=False,
        js_api=Api(),
        **kwargs,
    )

    started = {"done": False}

    def on_loaded() -> None:
        if started["done"]:
            return
        started["done"] = True
        threading.Thread(target=weather_loop, daemon=True).start()

    window.events.loaded += on_loaded
    window.events.closed += lambda: stop_event.set()
    try:
        webview.start(debug=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
