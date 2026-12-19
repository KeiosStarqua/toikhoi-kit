"""Bundled, self-contained showcase template for published audio sites."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .site import SiteManifest

_CSS = r"""
:root {
  color-scheme: dark;
  --bg: #070910;
  --bg-2: #0d1120;
  --panel: rgba(22, 27, 45, .78);
  --panel-strong: rgba(27, 33, 55, .92);
  --line: rgba(255, 255, 255, .09);
  --line-strong: rgba(255, 255, 255, .16);
  --text: #f4f6fc;
  --muted: #a5aec7;
  --faint: #7f89a6;
  --accent: #8d7dff;
  --accent-soft: rgba(141, 125, 255, .16);
  --teal: #4ad8cb;
  --teal-soft: rgba(74, 216, 203, .14);
  --warm: #ffbd78;
  --shadow: 0 22px 60px rgba(0, 0, 0, .32);
  --radius: 22px;
}
[data-theme="light"] {
  color-scheme: light;
  --bg: #f4f3fb;
  --bg-2: #ffffff;
  --panel: rgba(255, 255, 255, .86);
  --panel-strong: rgba(255, 255, 255, .96);
  --line: rgba(28, 31, 56, .10);
  --line-strong: rgba(28, 31, 56, .18);
  --text: #171a2d;
  --muted: #5c6480;
  --faint: #7b839d;
  --accent: #6957ee;
  --accent-soft: rgba(105, 87, 238, .12);
  --teal: #0f9f95;
  --teal-soft: rgba(15, 159, 149, .12);
  --warm: #b76614;
  --shadow: 0 22px 60px rgba(50, 45, 110, .13);
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  min-height: 100vh;
  color: var(--text);
  background:
    radial-gradient(950px 620px at 10% -12%, var(--accent-soft), transparent 62%),
    radial-gradient(820px 540px at 96% 4%, var(--teal-soft), transparent 58%),
    linear-gradient(180deg, var(--bg), var(--bg-2) 55%, var(--bg));
  font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
    "Noto Sans", "Helvetica Neue", Arial, sans-serif;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
a { color: inherit; }
button, input { font: inherit; }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 3px; border-radius: 10px; }
.skip-link {
  position: fixed; left: 12px; top: -60px; z-index: 100;
  background: var(--panel-strong); color: var(--text); border: 1px solid var(--line-strong);
  padding: 10px 14px; border-radius: 12px; text-decoration: none; font-weight: 650;
  transition: top .18s ease;
}
.skip-link:focus { top: 12px; }
.svg-sprite { position: absolute; width: 0; height: 0; overflow: hidden; }
.icon { width: 18px; height: 18px; display: block; flex: 0 0 auto; }
.shell {
  width: min(1120px, 100%); margin: 0 auto;
  padding: max(22px, env(safe-area-inset-top)) 18px max(56px, env(safe-area-inset-bottom));
}
.hero { padding: 18px 2px 14px; }
.hero-top { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.eyebrow {
  display: inline-flex; align-items: center; gap: 8px; width: fit-content;
  font-size: 12px; font-weight: 700; letter-spacing: .13em; text-transform: uppercase;
  color: var(--teal); border: 1px solid color-mix(in srgb, var(--teal) 35%, transparent);
  background: var(--teal-soft); padding: 6px 11px; border-radius: 999px;
}
.theme-btn {
  display: inline-grid; place-items: center; width: 44px; height: 44px;
  border-radius: 14px; border: 1px solid var(--line); background: var(--panel);
  color: var(--text); cursor: pointer; transition: transform .15s ease, border-color .15s ease;
}
.theme-btn:hover { border-color: var(--line-strong); }
.theme-btn:active { transform: scale(.95); }
.theme-btn .icon { width: 20px; height: 20px; }
.theme-btn .icon-moon { display: none; }
[data-theme="light"] .theme-btn .icon-sun { display: none; }
[data-theme="light"] .theme-btn .icon-moon { display: block; }
h1 {
  margin: 14px 0 8px; font-size: clamp(34px, 7.4vw, 64px); line-height: 1.03;
  letter-spacing: -0.045em; font-weight: 800;
  background: linear-gradient(100deg, var(--text) 4%, var(--accent) 55%, var(--teal) 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.subtitle { margin: 0; max-width: 72ch; color: var(--muted); font-size: clamp(14px, 1.6vw, 16px); }
.meta-row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.pill {
  font-size: 12px; color: var(--muted); padding: 5px 10px; border-radius: 999px;
  border: 1px solid var(--line); background: var(--panel);
}
nav.jump {
  position: sticky; top: 0; z-index: 20; display: flex; gap: 8px; overflow-x: auto;
  margin: 10px -8px 20px; padding: 10px 8px; scrollbar-width: none;
  background: linear-gradient(to bottom, color-mix(in srgb, var(--bg) 92%, transparent),
    color-mix(in srgb, var(--bg) 62%, transparent) 72%, transparent);
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
}
nav.jump::-webkit-scrollbar { display: none; }
nav.jump a {
  flex: 0 0 auto; text-decoration: none; font-size: 13px; font-weight: 700;
  padding: 9px 14px; min-height: 40px; display: inline-flex; align-items: center;
  border-radius: 999px; border: 1px solid var(--line); background: var(--panel-strong);
  transition: transform .15s ease, border-color .15s ease, background .15s ease;
}
nav.jump a:hover { border-color: color-mix(in srgb, var(--accent) 60%, transparent); }
nav.jump a:active { transform: scale(.96); }
nav.jump a.featured {
  border-color: color-mix(in srgb, var(--teal) 55%, transparent); color: var(--teal);
}
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
@media (max-width: 800px) { .grid { grid-template-columns: 1fr; } }
.card {
  position: relative; scroll-margin-top: 82px; overflow: hidden;
  padding: 20px; border-radius: var(--radius);
  border: 1px solid var(--line); background: var(--panel); box-shadow: var(--shadow);
  backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
  transition: transform .2s ease, border-color .2s ease;
}
@media (hover: hover) { .card:hover { transform: translateY(-2px); border-color: var(--line-strong); } }
.card::before {
  content: ""; position: absolute; inset: 0 0 auto 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--line-strong), transparent);
}
.card.featured {
  border-color: color-mix(in srgb, var(--teal) 42%, transparent);
  box-shadow: 0 22px 70px color-mix(in srgb, var(--teal) 10%, transparent), var(--shadow);
}
.card-head { display: flex; align-items: flex-start; gap: 12px; }
.vnum {
  flex: 0 0 auto; width: 48px; height: 48px; border-radius: 15px; display: grid;
  place-items: center; font-weight: 800; font-size: 17px; letter-spacing: -0.03em;
  background: linear-gradient(145deg, var(--accent-soft), var(--teal-soft));
  border: 1px solid var(--line-strong);
}
.titles { flex: 1; min-width: 0; }
.titles h2 { margin: 0; font-size: 19px; line-height: 1.22; letter-spacing: -0.02em; }
.titles p { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.badge {
  flex: 0 0 auto; font-size: 11px; font-weight: 750; letter-spacing: .04em;
  padding: 5px 9px; border-radius: 999px; white-space: nowrap;
  color: var(--accent); background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 28%, transparent);
}
.badge.latest {
  color: #08201d; border-color: transparent;
  background: linear-gradient(120deg, #96f4ea, var(--teal));
}
.desc { margin: 12px 0 12px; color: var(--muted); font-size: 14px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.chip {
  font-size: 11px; color: var(--muted); border: 1px solid var(--line);
  background: color-mix(in srgb, var(--panel-strong) 70%, transparent);
  padding: 4px 8px; border-radius: 8px;
}
.player {
  margin-top: 10px; padding: 12px; border-radius: 17px;
  border: 1px solid var(--line); background: color-mix(in srgb, var(--bg) 42%, transparent);
  transition: border-color .2s ease, background .2s ease;
}
.player.is-playing {
  border-color: color-mix(in srgb, var(--teal) 46%, transparent);
  background: color-mix(in srgb, var(--teal) 7%, var(--bg) 42%);
}
.player-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
.track-label {
  display: inline-flex; align-items: center; gap: 7px; font-size: 12px; font-weight: 750;
  letter-spacing: .07em; text-transform: uppercase;
}
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 12px var(--accent); }
.player[data-kind="final"] .dot { background: var(--teal); box-shadow: 0 0 12px var(--teal); }
.track-note { font-size: 11px; color: var(--faint); }
.player-body { display: flex; align-items: center; gap: 12px; }
.play-btn {
  flex: 0 0 auto; width: 48px; height: 48px; border-radius: 50%; display: grid; place-items: center;
  cursor: pointer; color: var(--text); border: 1px solid var(--line-strong);
  background: linear-gradient(145deg, var(--accent-soft), var(--teal-soft));
  transition: transform .15s ease, background .15s ease;
}
.play-btn:hover { background: color-mix(in srgb, var(--accent) 22%, transparent); }
.play-btn:active { transform: scale(.94); }
.play-btn:disabled { opacity: .45; cursor: not-allowed; }
.play-btn .icon { width: 20px; height: 20px; margin-left: 2px; }
.play-btn .icon-pause { display: none; margin-left: 0; }
.player.is-playing .play-btn .icon-play { display: none; }
.player.is-playing .play-btn .icon-pause { display: block; }
.timeline { flex: 1; min-width: 0; }
.seek {
  --progress: 0%;
  -webkit-appearance: none; appearance: none; width: 100%; height: 24px;
  background: transparent; cursor: pointer; display: block; margin: 0;
}
.seek::-webkit-slider-runnable-track {
  height: 6px; border-radius: 999px;
  background: linear-gradient(to right, var(--teal) var(--progress), var(--line-strong) var(--progress));
}
.seek::-moz-range-track { height: 6px; border-radius: 999px; background: var(--line-strong); }
.seek::-moz-range-progress { height: 6px; border-radius: 999px; background: var(--teal); }
.seek::-webkit-slider-thumb {
  -webkit-appearance: none; appearance: none; width: 16px; height: 16px; border-radius: 50%;
  background: var(--text); border: 2px solid var(--teal); margin-top: -5px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, .35);
}
.seek::-moz-range-thumb {
  width: 14px; height: 14px; border-radius: 50%; background: var(--text);
  border: 2px solid var(--teal);
}
.seek:disabled { opacity: .5; cursor: default; }
.times { display: flex; justify-content: space-between; font-size: 11px; color: var(--faint); margin-top: 2px; }
.player-audio { display: none; }
.player-error { margin: 8px 0 0; font-size: 12px; color: var(--warm); }
.empty {
  margin-top: 12px; padding: 15px; border-radius: 17px; color: var(--muted); font-size: 13px;
  border: 1px dashed var(--line-strong); background: color-mix(in srgb, var(--panel-strong) 35%, transparent);
}
footer { margin-top: 32px; text-align: center; color: var(--faint); font-size: 12px; }
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  *, *::before, *::after { transition: none !important; animation: none !important; }
}
"""

_JS = r"""
(() => {
  const root = document.documentElement;
  const saved = localStorage.getItem('tk-theme');
  if (saved === 'light' || saved === 'dark') root.dataset.theme = saved;
  const toggle = document.getElementById('theme-toggle');
  const applyThemeLabel = () => {
    const light = root.dataset.theme === 'light';
    toggle.setAttribute('aria-label', light ? 'Chuyển sang giao diện tối' : 'Chuyển sang giao diện sáng');
    toggle.title = light ? 'Giao diện tối' : 'Giao diện sáng';
  };
  if (toggle) {
    applyThemeLabel();
    toggle.addEventListener('click', () => {
      const next = root.dataset.theme === 'light' ? 'dark' : 'light';
      root.dataset.theme = next;
      localStorage.setItem('tk-theme', next);
      applyThemeLabel();
    });
  }

  const players = [...document.querySelectorAll('.player')];
  const audios = [];
  const formatTime = (s) => {
    if (!Number.isFinite(s) || s < 0) return '0:00';
    const m = Math.floor(s / 60);
    const sec = Math.floor(s % 60);
    return m + ':' + String(sec).padStart(2, '0');
  };

  players.forEach((player) => {
    const audio = player.querySelector('audio');
    const button = player.querySelector('.play-btn');
    const seek = player.querySelector('.seek');
    const cur = player.querySelector('.t-cur');
    const dur = player.querySelector('.t-dur');
    const error = player.querySelector('.player-error');
    if (!audio || !button || !seek) return;
    audios.push(audio);
    const label = player.dataset.label || 'audio';

    const setPaused = () => {
      player.classList.remove('is-playing');
      button.setAttribute('aria-label', 'Phát ' + label);
    };
    const setPlaying = () => {
      player.classList.add('is-playing');
      button.setAttribute('aria-label', 'Tạm dừng ' + label);
    };
    const syncProgress = () => {
      const d = audio.duration;
      if (Number.isFinite(d) && d > 0) {
        const p = Math.min(1, audio.currentTime / d);
        seek.value = String(Math.round(p * 1000));
        seek.style.setProperty('--progress', (p * 100).toFixed(1) + '%');
      }
      cur.textContent = formatTime(audio.currentTime);
    };

    button.addEventListener('click', async () => {
      error.hidden = true;
      if (audio.paused) {
        try {
          await audio.play();
        } catch (err) {
          error.hidden = false;
          error.textContent = 'Không phát được file này. Thử tải lại trang.';
          setPaused();
        }
      } else {
        audio.pause();
      }
    });
    audio.addEventListener('play', () => {
      audios.forEach((other) => { if (other !== audio && !other.paused) other.pause(); });
      setPlaying();
      if ('mediaSession' in navigator && window.MediaMetadata) {
        try {
          navigator.mediaSession.metadata = new MediaMetadata({
            title: label,
            artist: document.querySelector('h1')?.textContent || '',
          });
        } catch (_) {}
      }
    });
    audio.addEventListener('pause', setPaused);
    audio.addEventListener('ended', () => {
      setPaused();
      seek.value = '0';
      seek.style.setProperty('--progress', '0%');
      cur.textContent = '0:00';
    });
    audio.addEventListener('loadedmetadata', () => {
      dur.textContent = formatTime(audio.duration);
      seek.disabled = false;
      syncProgress();
    });
    audio.addEventListener('durationchange', () => {
      dur.textContent = formatTime(audio.duration);
    });
    audio.addEventListener('timeupdate', syncProgress);
    audio.addEventListener('error', () => {
      error.hidden = false;
      error.textContent = 'Không tải được file âm thanh này.';
      button.disabled = true;
      setPaused();
    });
    seek.addEventListener('input', () => {
      const d = audio.duration;
      if (!Number.isFinite(d) || d <= 0) return;
      const p = Number(seek.value) / 1000;
      audio.currentTime = p * d;
      seek.style.setProperty('--progress', (p * 100).toFixed(1) + '%');
      cur.textContent = formatTime(audio.currentTime);
    });
  });
})();
"""

_SYMBOLS = {
    "play": (
        "M232.4,114.49,88.32,26.35a16,16,0,0,0-16.2-.3A15.86,15.86,0,0,0,64,39.87V216.13"
        "A15.94,15.94,0,0,0,80,232a16.07,16.07,0,0,0,8.36-2.35L232.4,141.51a15.81,15.81,"
        "0,0,0,0-27ZM80,215.94V40l143.83,88Z"
    ),
    "pause": (
        "M200,32H160a16,16,0,0,0-16,16V208a16,16,0,0,0,16,16h40a16,16,0,0,0,16-16V48"
        "A16,16,0,0,0,200,32Zm0,176H160V48h40ZM96,32H56A16,16,0,0,0,40,48V208a16,16,0,0,0,"
        "16,16H96a16,16,0,0,0,16-16V48A16,16,0,0,0,96,32Zm0,176H56V48H96Z"
    ),
    "sun": (
        "M120,40V16a8,8,0,0,1,16,0V40a8,8,0,0,1-16,0Zm72,88a64,64,0,1,1-64-64A64.07,64.07,"
        "0,0,1,192,128Zm-16,0a48,48,0,1,0-48,48A48.05,48.05,0,0,0,176,128ZM58.34,69.66A8,8,"
        "0,0,0,69.66,58.34l-16-16A8,8,0,0,0,42.34,53.66Zm0,116.68-16,16a8,8,0,0,0,11.32,"
        "11.32l16-16a8,8,0,0,0-11.32-11.32ZM192,72a8,8,0,0,0,5.66-2.34l16-16a8,8,0,0,0-11.32"
        "-11.32l-16,16A8,8,0,0,0,192,72Zm5.66,114.34a8,8,0,0,0-11.32,11.32l16,16a8,8,0,0,0,"
        "11.32-11.32ZM48,128a8,8,0,0,0-8-8H16a8,8,0,0,0,0,16H40A8,8,0,0,0,48,128Zm80,80a8,"
        "8,0,0,0-8,8v24a8,8,0,0,0,16,0V216A8,8,0,0,0,128,208Zm112-88H216a8,8,0,0,0,0,16h24"
        "a8,8,0,0,0,0-16Z"
    ),
    "moon": (
        "M233.54,142.23a8,8,0,0,0-8-2,88.08,88.08,0,0,1-109.8-109.8,8,8,0,0,0-10-10,104.84,"
        "104.84,0,0,0-52.91,37A104,104,0,0,0,136,224a103.09,103.09,0,0,0,62.52-20.88,104.84,"
        "104.84,0,0,0,37-52.91A8,8,0,0,0,233.54,142.23ZM188.9,190.34A88,88,0,0,1,65.66,67.11"
        "a89,89,0,0,1,31.4-26A106,106,0,0,0,96,56,104.11,104.11,0,0,0,200,160a106,106,0,0,0,"
        "14.92-1.06A89,89,0,0,1,188.9,190.34Z"
    ),
    "headphones": (
        "M201.89,54.66A103.43,103.43,0,0,0,128.79,24H128A104,104,0,0,0,24,128v56a24,24,0,0,0,"
        "24,24H64a24,24,0,0,0,24-24V144a24,24,0,0,0-24-24H40.36A88,88,0,0,1,128,40h.67a87.71,"
        "87.71,0,0,1,87,80H192a24,24,0,0,0-24,24v40a24,24,0,0,0,24,24h16a24,24,0,0,0,24-24V128"
        "A103.41,103.41,0,0,0,201.89,54.66ZM64,136a8,8,0,0,1,8,8v40a8,8,0,0,1-8,8H48a8,8,0,"
        "0,1-8-8V136Zm152,48a8,8,0,0,1-8,8H192a8,8,0,0,1-8-8V144a8,8,0,0,1,8-8h24Z"
    ),
}


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _slug_attr(value: str, fallback: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in value.strip().lower())
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return cleaned or fallback


def _render_player(
    label: str,
    src: str,
    note: str | None,
    kind: str,
) -> str:
    safe_kind = _slug_attr(kind, "beat")
    note_html = f'<span class="track-note">{_esc(note)}</span>' if note else ""
    return f"""
      <div class="player" data-kind="{safe_kind}" data-label="{_esc(label)}">
        <div class="player-head">
          <span class="track-label"><span class="dot"></span>{_esc(label)}</span>
          {note_html}
        </div>
        <div class="player-body">
          <button class="play-btn" type="button" aria-label="Phát {_esc(label)}">
            <svg class="icon icon-play" aria-hidden="true"><use href="#ph-play"></use></svg>
            <svg class="icon icon-pause" aria-hidden="true"><use href="#ph-pause"></use></svg>
          </button>
          <div class="timeline">
            <input class="seek" type="range" min="0" max="1000" value="0" step="1"
              aria-label="Tiến trình {_esc(label)}" disabled>
            <div class="times"><span class="t-cur">0:00</span><span class="t-dur">0:00</span></div>
          </div>
        </div>
        <p class="player-error" role="status" hidden></p>
        <audio class="player-audio" preload="metadata" playsinline src="{_esc(src)}"></audio>
      </div>"""


def render_site_html(manifest: SiteManifest, audio_srcs: dict[tuple[int, int], str]) -> str:
    """Render the bundled showcase HTML for a site manifest and resolved audio sources."""
    eyebrow = (
        f'<span class="eyebrow"><svg class="icon" aria-hidden="true"><use href="#ph-headphones">'
        f"</use></svg>{_esc(manifest.eyebrow)}</span>"
        if manifest.eyebrow
        else ""
    )
    subtitle = f'<p class="subtitle">{_esc(manifest.subtitle)}</p>' if manifest.subtitle else ""
    meta = "".join(f'<span class="pill">{_esc(item)}</span>' for item in manifest.meta)
    meta_html = f'<div class="meta-row">{meta}</div>' if meta else ""

    nav_links: list[str] = []
    cards: list[str] = []
    for i, section in enumerate(manifest.sections):
        anchor = _slug_attr(section.id or f"section-{i + 1}", f"section-{i + 1}")
        nav_label = section.id or f"#{i + 1}"
        cls = ' class="featured"' if section.featured else ""
        nav_links.append(f'<a href="#{anchor}"{cls}>{_esc(nav_label)}</a>')

        badge = ""
        if section.badge:
            badge_cls = "badge latest" if section.featured else "badge"
            badge = f'<span class="{badge_cls}">{_esc(section.badge)}</span>'
        subtitle_p = f"<p>{_esc(section.subtitle)}</p>" if section.subtitle else ""
        desc_p = f'<p class="desc">{_esc(section.description)}</p>' if section.description else ""
        chips = (
            '<div class="chips">'
            + "".join(f'<span class="chip">{_esc(chip)}</span>' for chip in section.chips)
            + "</div>"
            if section.chips
            else ""
        )
        players: list[str] = []
        for j, track in enumerate(section.audio):
            src = audio_srcs.get((i, j))
            if src is None:
                continue
            players.append(_render_player(track.label, src, track.note, track.kind))
        if not players:
            note = section.empty_note or "Chưa có file âm thanh cho mục này."
            players.append(f'<div class="empty">{_esc(note)}</div>')

        card_cls = "card featured" if section.featured else "card"
        cards.append(
            f"""
    <article class="{card_cls}" id="{anchor}">
      <div class="card-head">
        <div class="vnum">{_esc(nav_label)}</div>
        <div class="titles">
          <h2>{_esc(section.title)}</h2>
          {subtitle_p}
        </div>
        {badge}
      </div>
      {desc_p}
      {chips}
      {"".join(players)}
    </article>"""
        )

    symbols = "".join(
        f'<symbol id="ph-{name}" viewBox="0 0 256 256"><path d="{path}"/></symbol>'
        for name, path in _SYMBOLS.items()
    )
    footer = manifest.footer or manifest.title
    lang = _esc(manifest.lang or "vi")
    title = _esc(manifest.title)
    eyebrow_html = f'<div class="hero-top">{eyebrow}' if eyebrow else '<div class="hero-top">'
    theme_btn = (
        '<button class="theme-btn" id="theme-toggle" type="button" aria-label="Chuyển giao diện">'
        '<svg class="icon icon-sun" aria-hidden="true"><use href="#ph-sun"></use></svg>'
        '<svg class="icon icon-moon" aria-hidden="true"><use href="#ph-moon"></use></svg>'
        "</button>"
    )
    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#070910">
<title>{title}</title>
<style>{_CSS}</style>
</head>
<body>
<a class="skip-link" href="#main">Bỏ qua tới nội dung</a>
<svg class="svg-sprite" aria-hidden="true"><defs>{symbols}</defs></svg>
<div class="shell">
  <header class="hero">
    {eyebrow_html}{theme_btn}</div>
    <h1>{title}</h1>
    {subtitle}
    {meta_html}
  </header>
  <nav class="jump" aria-label="Danh sách phiên bản">{"".join(nav_links)}</nav>
  <main id="main" class="grid">{"".join(cards)}
  </main>
  <footer>{_esc(footer)}</footer>
</div>
<script>{_JS}</script>
</body>
</html>
"""
