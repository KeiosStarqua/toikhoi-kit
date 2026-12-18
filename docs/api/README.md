# Public API reference

Run `tk --help` or `tk <domain> [resource] <action> --help` for the CLI. All audio functions
take/return `toikhoi_kit.core.AudioBuffer` (float32, shape `(channels, frames)`) and are
non-destructive. CLI JSON output is emitted when stdout is piped (agents/scripts) or
`--format json`/`--json` is passed, and a short human view when stdout is a terminal or
`--format text` is passed. JSON envelopes are
`{schema_version, command, status, data, warnings, artifacts}` (errors on stderr with
`error`). `tk skill show` and `--skills` always print raw Markdown.

```python
from toikhoi_kit.core import AudioBuffer, TempoMap, mix_buffers
from toikhoi_kit.dsp import (
    Chain, HighPass, LowPass, BandPass, Notch, Compressor, Limiter, Gate,
    Reverb, Delay, Chorus, Saturator, Gain,
    compress, limit, gate, lowpass, highpass, bandpass, notch, adsr, envelope_follow,
    reverb, delay, chorus, saturate, pan, mid_side, stereo_width,
    time_stretch, pitch_shift, detect_clipping, detect_silence, detect_transients,
)
from toikhoi_kit.analysis import (
    tempo, onset_times, energy_curve, spectral_centroid, spectral_flatness,
    estimate_key, analyze,
)
from toikhoi_kit.vocal import VocalAnalyzer
from toikhoi_kit.theory import HarmonyEngine, parse_chord
from toikhoi_kit.midi import Note, MidiClip, write_midi, read_midi
from toikhoi_kit.rhythm import DrumPattern, load_preset, list_presets
from toikhoi_kit.synthesis import adsr, sine, saw, square, noise, synth_note, drum_hit
from toikhoi_kit.samples import Sample, SampleRegistry
from toikhoi_kit.arrangement import Song, Section, load_song, save_song, diff_arrangements
from toikhoi_kit.mixing import gain_stage, sidechain_duck, apply_automation, mix_tracks
from toikhoi_kit.mastering import lufs, normalize_loudness, limit_peak, master, analyze_master
from toikhoi_kit.providers import (
    MusicProvider, ProviderError, JobStore, MozartProvider, LocalProvider,
)
from toikhoi_kit.daw.ardour import ArdourSession, copy_session, render_session
from toikhoi_kit.pipeline import Pipeline, Stage, run_pipeline
from toikhoi_kit.skills import list_skills, get_skill, install_command, run_install
```

## Agent skills

`tk --skills` prints the bundled Markdown skills. `tk skill list|show <name>` inspects
them; `tk skill install` installs them into the current project via `bunx skills add`
(preferred) or `npx skills add`, copying to `.agents/skills/<name>/SKILL.md` and writing
`skills-lock.json`. `--skill`, `--agent`, `--force`, `--runtime`, `--cwd`, `--dry-run`, and
`--json` are supported. From Python, use `toikhoi_kit.skills.install_command()` or
`run_install()`. Deprecated `tk skills ...` aliases remain during migration.

## Examples

```python
# Processing chain
buf = AudioBuffer.load("vocal.wav")
processed = Chain([HighPass(90), Compressor(threshold_db=-20, ratio=3), Reverb(wet=0.1)]).process(buf)

# Vocal report
report = VocalAnalyzer.analyze("vocal.wav", bpm=134, key="Db major")
print(report.phrases, report.high_intensity_regions)
data = report.to_dict()

# Harmony
engine = HarmonyEngine(key="Db major", bpm=134)
prog = ["Dbmaj7", "Ab", "Bbm7", "Gbmaj7"]
rep = engine.validate_progression(prog)
bass = engine.generate_bassline(prog, bars_per_chord=1)
voicing = engine.generate_voicings("Bbm7", inversion=1)

# Drums
pattern = load_preset("bedroom_pop", bpm=134, bars=2)
pattern = pattern.humanize(timing_ms=8, velocity_percent=12, seed=42)
pattern.export_midi("drums.mid")
audio = pattern.render()

# Arrangement
song = Song(name="my-song", bpm=134, key="Db major")
song.add_section("intro", bars=8).add("keys", "pad")
song.add_section("chorus_2", bars=16).add("drums", "sub_bass", "keys", "vocal").automate(
    track="keys", parameter="gain_db", value=-3.0, bar=8.0
)
ir = song.to_ir()
save_song(song, "arrangement.yaml")

# Samples
sample = Sample.ingest("drums.wav", instrument="drums", style="bedroom-pop", tags=["warm"])
analysis = sample.analyze()
clips = sample.chop(mode="bars", bars=1, target_bpm=134)
for clip in clips:
    clip.apply_edge_fades(3.0).buffer.save(f"chops/{clip.metadata.id}.wav")
registry = SampleRegistry("library/samples/registry.json")
registry.register(sample)

# Mastering QC
print(analyze_master(audio))

# Providers
provider = MozartProvider.from_env()          # reads MOZART_API_KEY / base URL
job = provider.generate(MusicRequest(prompt="bedroom pop keys loop", instrument="keys", bpm=134, key="Db major", bars=8))
paths = provider.wait_and_download(job, "generated/", fmt="wav")

# Ardour
session = ArdourSession("v6")
print(session.inspect())
copy_session("v6", "v7")                       # new XML + new UUID; audio/peaks symlinked
copy_session("v6", "v7", name="my-song-v7")    # optional project name, folder stays v7
render_session("v7", "renders/v7.wav", bits=24)

# Pipeline
results = run_pipeline("pipeline.yaml", workdir="out")
```

See module docstrings for argument details. `AGENTS.md` documents development rules.
