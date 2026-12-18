# Ardour live control — roadmap and implementation intent

Status: **proposed, not implemented.** Notes captured from design research; the exact Lua
bindings and OSC command signatures have not yet been verified against the installed Ardour 9.11.

## Goal

Let Python agents and `tk` control a **running** Ardour GUI session (playback, mixing, plugin
parameters, feedback) and, where live control falls short, manipulate a session offline through
Ardour's engine or session XML. Python stays the primary language of `toikhoi-kit`; Lua and C++
are only native adapters.

## What already exists in the repo

- Offline `daw/ardour` package operating on session XML / CLI tools: session inspection, tracks,
  regions, plugins, automation, tempo map, alignment, render, backups/transactions
  (`tk daw ardour ...`).
- No live OSC transport, no `ardour9-lua` subprocess backend, no event feedback yet.

## Integration methods

| Method | Language | Live session | Capability |
| ------ | -------- | ------------ | ---------- |
| OSC | Python, Lua, Rust | Yes | Remote control |
| Embedded Lua API | Lua | Yes | Deep DAW integration |
| `ardour9-lua` | Lua | No, separate session instance | Headless automation |
| Session XML | Python, Rust | No | Offline session modification |
| Custom control surface | C++ | Yes | Advanced native integration |

Key constraints:

- Track IDs in OSC are strip identifiers, not necessarily persistent Ardour route IDs.
- `ardour9-lua` loads its own session instance; it does not attach to the running GUI process and
  must not write to a session open in the GUI.
- There is no standard remote Lua execution API into a running Ardour. Embedded Lua runs in
  Editor Action/Hook, Session Script, DSP Script or Console contexts, cannot freely load external
  modules (so no LuaSocket-based RPC server), and does not expose custom OSC receiver registration.
- Full live structural editing (regions, MIDI, automation, undo/events) likely requires a custom
  native control surface ("Ardour Bridge"), not just OSC/Lua.

## Proposed architecture

Three backends behind one Python interface.

```
src/toikhoi_kit/
└── ardour/
    ├── client.py
    ├── models.py
    ├── events.py
    ├── capabilities.py
    ├── backends/
    │   ├── osc.py
    │   ├── lua.py
    │   └── rpc.py
    └── lua/
        ├── inspect.lua
        ├── tracks.lua
        ├── regions.lua
        ├── plugins.lua
        └── automation.lua
native/
└── ardour-bridge/
```

Existing `daw/ardour` XML code should be reused for offline operations rather than duplicated.

### Target Python surface (illustrative)

```python
from toikhoi_kit.ardour import Ardour

daw = Ardour.connect()
track = daw.tracks.create(name="Electric Guitar", kind="audio")
track.regions.import_audio("samples/guitar.wav", bar=17)
track.plugins.insert("Reverb")
track.gain = -12.0
daw.session.save()
```

### Phase 1 OSC sketch (illustrative, unverified)

- Ardour: Edit → Preferences → Control Surfaces → Open Sound Control (OSC); default port 3819.
- Client example: `python-osc` UDP client; addresses such as `/transport_play`,
  `/transport_stop`, `/save_state`, `/goto_start`, `/strip/gain`, `/strip/mute`, `/strip/solo`,
  `/strip/pan_stereo_position`, `/access_action`.

## Feature matrix

| Feature | OSC | Headless Lua | Proposed RPC |
| ------- | --- | ------------ | ------------ |
| Live playback | Yes | No* | Yes |
| Live mixing | Yes | No* | Yes |
| Read session objects | Partial | Yes | Yes |
| Create tracks | Limited | Yes | Yes |
| Edit regions | Limited | Yes | Yes |
| Manipulate MIDI | Limited | Partial | Yes |
| Event subscriptions | Partial | Limited | Yes |
| No GUI required | No** | Yes | Depends |

\* Headless Lua controls its own session, not the running GUI instance.
\*\* OSC needs a running Ardour with OSC enabled.

## Roadmap

1. **Phase 1 — Python OSC SDK:** live playback, mixing, plugin parameters and feedback. Low complexity.
2. **Phase 2 — Lua execution backend:** session inspection, arrangement, track creation, batch
   editing via `ardour9-lua`. Medium complexity.
3. **Phase 3 — Native Ardour Bridge:** persistent bidirectional RPC, live structural editing and
   event subscriptions (custom control surface, may need Ardour changes). High complexity.
4. **Phase 4 — Agent integration:** typed tools, capability discovery, operation validation, undo
   and structured responses.

Proposed RPC method domains: session (`info`, `save`), transport (`play`, `seek`), tracks
(`create`, `list`, `remove`), regions (`split`, `move`, `trim`), MIDI (`insert_notes`,
`remove_notes`), plugins (`insert`, `set_parameter`), tempo (`set`, `add_marker`), automation
(`write`, `read`), events (`subscribe`, `unsubscribe`), editor (`select`, `undo`).

## Verification before implementation

- Confirm `ardour9-lua` availability and which session objects/bindings it exposes in the
  installed version (Ardour 9.11).
- Confirm OSC endpoint coverage and argument signatures against the installed Ardour.
- Use synthetic/isolated tests (mock UDP socket, temp sessions); no network calls in tests.

## References

- Ardour source: https://github.com/Ardour/ardour
- Lua bindings: `libs/ardour/luabindings.cc`
- Lua examples: `share/scripts`
- Control surfaces: `libs/surfaces`
- OSC manual: https://manual.ardour.org/using-control-surfaces/controlling-ardour-with-osc/
- Lua scripting manual: https://manual.ardour.org/lua-scripting/
- python-osc: https://github.com/attwad/python-osc
