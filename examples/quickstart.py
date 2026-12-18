"""Quick SDK usage example (run from the repo root with: uv run python examples/quickstart.py)."""

from pathlib import Path

from toikhoi_kit.arrangement import Song
from toikhoi_kit.audio import AudioBuffer
from toikhoi_kit.dsp import Chain, Compressor, HighPass, Reverb, saturate
from toikhoi_kit.mastering import analyze_master
from toikhoi_kit.rhythm import load_preset
from toikhoi_kit.theory import HarmonyEngine

out_dir = Path("out/quickstart")
out_dir.mkdir(parents=True, exist_ok=True)

# 1. A drum pattern from the preset library, rendered deterministically.
pattern = load_preset("bedroom_pop", bpm=120, bars=2)
pattern.humanize(timing_ms=6, velocity_percent=10, seed=42)
drums = pattern.render()
drums.save(out_dir / "drums.wav")

# 2. Process it through a composable DSP chain.
processed = Chain([HighPass(30), Compressor(threshold_db=-14, ratio=2.5), Reverb(wet=0.12)]).process(drums)
processed = saturate(processed, drive_db=2.0)
processed.save(out_dir / "drums_processed.wav")
print("drums:", analyze_master(processed))

# 3. Validate a harmonic progression.
engine = HarmonyEngine(key="C major", bpm=120)
report = engine.validate_progression(["C", "G", "Am", "F"])
print("harmony ok:", report.ok, [item.degree_label for item in report.items])

# 4. Describe an arrangement as DAW-agnostic IR.
song = Song(name="demo", bpm=120, key="C major")
song.add_section("intro", bars=8).add("keys", "pad")
song.add_section("chorus_1", bars=16).add("drums", "sub_bass", "keys", "vocal").automate(
    track="keys", parameter="gain_db", value=-3.0, bar=8.0
)
print("total bars:", song.total_bars, "tracks:", song.tracks)

# 5. Inspect any buffer.
tone = AudioBuffer.silence(1.0, sr=48_000, channels=2)
print("buffer:", tone.info())
