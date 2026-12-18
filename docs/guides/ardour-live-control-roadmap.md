# Ardour live control — roadmap and implementation intent

Status: **OSC implemented; live bridge proposed.** `daw/ardour/osc.py` (`python-osc`) covers the
Ardour 9.11 OSC surface: transport/editing, all registered `/strip`, `/master`, `/monitor`,
`/select`, `/cue`, `/set_surface`, plugin/send, marker, zoom/scroll/bank and trigger endpoints,
plus reply collection on port 8000 (`request`/`receive`/`query_strip_state`). CLI shortcuts:
`tk daw ardour osc play|stop|save|goto-start|gain|mute|solo|pan|action` and generic
`osc send ADDRESS [ARGS...]`, `osc trigger NAME [--value V]`, `osc query ADDRESS [ARGS...]`,
`osc actions`; `osc enable|disable|status` edits the Ardour user config (`active="1" config=""`;
Ardour 9.11 ignores protocol entries without `config`). Still proposed: embedded-Lua IPC bridge
and event subscriptions. Two items to verify first:

1. Whether a registered Lua Action can be triggered through OSC (`/access_action`).
2. The actual Lua API bindings exposed by Ardour 9.11.

## Goal

Let Python agents and `tk` control a **running** Ardour GUI session without restarting Ardour,
editing session XML on disk, or emulating mouse/keyboard. Preferred split:

- **Embedded Lua** = execution layer inside Ardour (short operations on the GUI thread).
- **Python** = control layer (IPC, heavy work, validation, agent integration).
- **OSC** = communication/trigger layer.
- No Ardour source fork needed for the initial design; a native C++ bridge stays optional.

## What already exists in the repo

- Offline `daw/ardour` package over session XML / CLI tools: session inspection, tracks,
  regions, plugins, automation, tempo map, alignment, render, backups/transactions
  (`tk daw ardour ...`).
- `ardour9-lua` available locally for headless automation.
- Live OSC client (all Ardour 9.11 OSC endpoints + query replies) — see `daw/ardour/osc.py`.
- No embedded-Lua IPC bridge or live event subscription yet.

## Integration methods

| Method | Language | Live session | Capability |
| ------ | -------- | ------------ | ---------- |
| OSC | Python, Lua, Rust | Yes | Remote control |
| Embedded Lua API | Lua | Yes | Deep DAW integration |
| `ardour9-lua` | Lua | No, separate session instance | Headless automation |
| Session XML | Python, Rust | No | Offline session modification |
| Custom control surface | C++ | Yes | Advanced native integration |

Key constraints:

- Embedded Lua is a Lua runtime inside Ardour's C++ process exposing DAW objects (`Session`,
  `Editor`, `ARDOUR`, ...). **It is not an RPC server by default** — an external process needs a
  bridge to submit work.
- Track IDs in OSC are strip identifiers, not necessarily persistent Ardour route IDs.
- `ardour9-lua` loads its own session instance; it does not attach to the running GUI and must
  not write to a session open in the GUI.
- Embedded Lua cannot freely load arbitrary external modules (so no LuaSocket-based RPC server)
  and exposes no custom OSC receiver registration.
- Full live structural editing (regions, MIDI, automation, undo/events) can later justify a
  native "Ardour Bridge" control surface, but is not the first step.

## Embedded Lua environments

| Environment | Runs when | Agent use |
| ----------- | --------- | --------- |
| Editor Action | An action is triggered | Good fit for bridge entry points |
| Editor Hook | Ardour emits a signal | Good fit for event mirroring |
| Session Script | Every audio cycle | Real-time automation only |
| DSP Script | Signal processing | Audio/MIDI plugin authoring |
| Script Console (Window → Scripting) | Interactive input | Debugging / API experiments |

Editor Action and Editor Hook run on the GUI thread; Session Script runs on the real-time audio
thread. `Editor` exists only in GUI-context Lua; `Session` is available for tracks, buses,
plugins, regions, playlists, tempo and transport.

Illustrative Lua (unverified) for Script Console:

```lua
for route in Session:get_routes():iter() do
    print(route:name())
end

print(Session:name())
print(Session:transport_rolling())
print(Session:transport_sample())

local route = Session:route_by_name("Vocal")
if not route:isnil() then
    route:gain_control():set_value(
        10 ^ (-6 / 20),
        PBD.GroupControlDisposition.NoGroup
    )
end

Session:goto_start()
```

## Proposed architecture: OSC + File IPC + Embedded Lua

```
src/toikhoi_kit/daw/ardour/
├── client.py        # live client entry point
├── protocol.py      # request/response/event models
├── osc.py           # OSC trigger transport
├── transport.py
├── tracks.py
├── regions.py
├── plugins.py
└── events.py
integrations/ardour/
├── bridge_action.lua    # Editor Action: read request, dispatch, write response
├── bridge_events.lua    # Editor Hook: signals -> events
└── bridge_install.py    # install scripts/actions into Ardour config
tests/ardour/
```

Existing `daw/ardour` XML/CLI operations (inspect, copy, render, alignment, transactions and
the `tk daw ardour session|track|region|plugin|automation|grid|project` commands) stay
supported for agents that want offline edits; keep them alongside live OSC and do not
duplicate their logic in live code.

### IPC protocol

Python writes a JSON request into an IPC directory, triggers the Lua action via OSC, and reads the
JSON response. Proposed layout under `$XDG_RUNTIME_DIR/toikhoi-ardour/` (or a configurable dir):

```
requests/  responses/  events/
```

Request:

```json
{
  "id": "req-001",
  "method": "track.set_gain",
  "params": {"track": "Vocal", "gain_db": -6}
}
```

Response:

```json
{
  "id": "req-001",
  "success": true,
  "result": {"track": "Vocal", "gain_db": -6}
}
```

Trigger from Python (example uses `python-osc`):

```python
from pythonosc.udp_client import SimpleUDPClient
client = SimpleUDPClient("127.0.0.1", 3819)
client.send_message("/access_action", action_name)
```

Ardour OSC: Edit → Preferences → Control Surfaces → Open Sound Control (OSC), default port 3819.
`action_name` must match the real action slot in Ardour 9.11.

Lua dispatcher sketch (needs a pure-Lua JSON parser, file I/O, response writing and error
handling added):

```lua
local handlers = {}

handlers["track.set_gain"] = function(params)
    local route = Session:route_by_name(params.track)
    assert(not route:isnil(), "Track not found")
    route:gain_control():set_value(
        10 ^ (params.gain_db / 20),
        PBD.GroupControlDisposition.NoGroup
    )
    return {track = params.track, gain_db = params.gain_db}
end

local function dispatch(request)
    local handler = assert(handlers[request.method], "Unknown method")
    return handler(request.params)
end
```

### Events

Editor Hook scripts subscribe to Ardour signals and forward them outward (e.g. official OSC
event-hook example pattern):

| Signal | Use |
| ------ | --- |
| `SetSession` | Session opened |
| `TransportStateChange` | Playback state changed |
| `SoloActive` | Solo state changed |
| `RegionsPropertyChanged` | Region properties edited |
| `Exported` | Audio exported |

Agents then update their view of the arrangement without polling the `.ardour` file.

### Safety rule (real-time thread)

Never run HTTP/RPC servers, file polling, SQLite queries, `os.execute()`/Python calls, AI
inference, blocking sockets or request loops in a Session Script (audio thread) — audio dropouts,
xruns or DAW hangs. Keep IPC and heavy work in Python; Lua does short operations on the GUI
thread. Live mix state is not saved to the session XML until save/export.

## Proposed typed commands

Fixed commands are preferred over asking the model to write Lua for every action. Names below are
intent, not necessarily the final CLI spelling (existing offline commands live under
`tk daw ardour ...`):

| Command | Function |
| ------- | -------- |
| `kit daw status` | Check bridge connection |
| `kit daw session info` | Read current session |
| `kit daw track ls` | List tracks |
| `kit daw track create` | Create track |
| `kit daw track gain` | Set track volume |
| `kit daw track mute` | Mute track |
| `kit daw region ls` | List regions |
| `kit daw region move` | Move region |
| `kit daw region split` | Split region |
| `kit daw region fade` | Create fade |
| `kit daw plugin ls` | List plugins |
| `kit daw plugin set` | Set plugin parameter |
| `kit daw transport play` | Playback play |
| `kit daw transport stop` | Stop playback |
| `kit daw event watch` | Watch events |
| `kit daw session save` | Save session |
| `kit daw lua exec` | Execute Lua (advanced) |

Example agent mixing session:

```
kit daw track gain Vocal --db -3
kit daw track gain Bass --db -8
kit daw track mute Pad
kit daw transport play
```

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

1. **Embedded Lua proof of concept** — in Script Console: list tracks, read transport, set track gain.
2. **Live RPC bridge** — File IPC, OSC trigger, Lua dispatcher, Python client.
3. **Event-driven integration** — sync Ardour signals into `toikhoi-kit`.
4. **Agent control SDK** — typed commands, validation, undo, batch operations, structured errors.
5. **Native C++ bridge (optional)** — only if Lua/OSC limits actually block the system.

From the earlier research, the same phases map to: OSC live playback/mixing/plugin params;
headless `ardour9-lua` backend for inspection/arrangement/batch edits; optional native RPC with
persistent bidirectional protocol, structural editing and subscriptions; typed agent tools with
capability discovery, validation, undo and structured responses.

Proposed RPC method domains (from earlier notes): session (`info`, `save`), transport (`play`,
`seek`), tracks (`create`, `list`, `remove`), regions (`split`, `move`, `trim`), MIDI
(`insert_notes`, `remove_notes`), plugins (`insert`, `set_parameter`), tempo (`set`,
`add_marker`), automation (`write`, `read`), events (`subscribe`, `unsubscribe`), editor
(`select`, `undo`). For this design, `track.set_gain`, `track.mute` etc. join the same dispatcher.

## Verification before implementation

- Confirm `ardour9-lua` availability and the session objects/bindings it exposes in Ardour 9.11.
- Confirm Lua bindings (`Session:route_by_name`, gain control, `PBD.GroupControlDisposition`,
  transport calls) in the installed version.
- Confirm whether OSC can trigger a registered Lua Action, and its action slot name.
- Confirm Editor Hook signal names and hook installation path in Ardour 9.11.
- Use synthetic/isolated tests (temp IPC dirs, mocked OSC socket, no GUI required); no network
  calls in tests.

## References

- Ardour source: https://github.com/Ardour/ardour
- Lua bindings: `libs/ardour/luabindings.cc`
- Lua examples: `share/scripts`
- OSC event hook example: `share/scripts/_osc_hook_example.lua`
- Lua scripting manual: https://manual.ardour.org/lua-scripting/
- Lua API class reference: https://manual.ardour.org/lua-scripting/class_reference/
- Control surfaces: `libs/surfaces`
- OSC manual: https://manual.ardour.org/using-control-surfaces/controlling-ardour-with-osc/
- python-osc: https://github.com/attwad/python-osc
