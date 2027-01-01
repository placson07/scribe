"""Speak a known English sentence with Windows SAPI and transcribe it with TinyASR."""
import array
import sys
import wave
from pathlib import Path

STAGE = Path(__file__).resolve().parents[1] / "stage"
sys.path.insert(0, str(STAGE))

PHRASE = "The quick brown fox jumps over the lazy dog."
WAV = Path(__file__).resolve().parent / "_tinyasr_en.wav"


def pcm16_mono_16k(path):
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    if width != 2:
        raise RuntimeError(f"expected 16-bit wav, got width {width}")
    samples = array.array("h")
    samples.frombytes(frames)
    if channels == 2:
        samples = array.array("h", samples[::2])
    elif channels != 1:
        raise RuntimeError(f"unsupported channels {channels}")
    if rate != 16000:
        step = rate / 16000
        out = array.array("h")
        pos = 0.0
        last = len(samples) - 1
        while int(pos) < last:
            i = int(pos)
            frac = pos - i
            value = samples[i] * (1 - frac) + samples[i + 1] * frac
            out.append(int(value))
            pos += step
        samples = out
    return samples.tobytes()


def synthesize(path):
    import subprocess
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{path}'); "
        f"$s.Speak('{PHRASE}'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)


def main():
    if not WAV.exists():
        synthesize(WAV)
    from tinyasr_engine import TinyAsr
    pcm = pcm16_mono_16k(WAV)
    result = TinyAsr().decode(pcm)
    print(result["text"])
    print(f"inference_ms={result['inference']} audio_s={result['seconds']} threads={result['engine']['threads']}")
    words = set(result["text"].lower().replace(".", "").replace(",", "").split())
    needed = {"quick", "brown", "fox", "lazy", "dog"}
    missing = needed - words
    if missing:
        raise SystemExit(f"missing words: {sorted(missing)}")


if __name__ == "__main__":
    main()
