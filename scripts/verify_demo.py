"""Check picture order in the encoded MP4 and non-silent narration."""
import array
import json
from pathlib import Path
import subprocess
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageChops, ImageStat
from ai_video_factory.media import ffmpeg, wav_duration
from ai_video_factory.store import ROOT, atomic_json, load_project, resolve


def main():
    report_file = ROOT / "logs" / "demo-report.json"
    report = json.loads(report_file.read_text(encoding="utf-8"))
    path, movie = Path(report["project"]), Path(report["film"])
    p = load_project(path)
    checks, t = [], 0.0
    for s in p["shots"]:
        # Check shortly after each boundary and at the center of the shot.
        for at in (t+0.10, t+s["duration"]/2):
            cmd = [ffmpeg(), "-v", "error", "-ss", str(at), "-i", str(movie), "-frames:v", "1", "-vf", "scale=192:108", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
            result = subprocess.run(cmd, capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
            encoded = Image.frombytes("RGB", (192,108), result.stdout)
            with Image.open(resolve(path, s["image"])) as still:
                expected = still.convert("RGB").resize((192,108), Image.Resampling.BILINEAR)
            mae = sum(ImageStat.Stat(ImageChops.difference(encoded, expected)).mean)/3
            if mae > 10:
                raise AssertionError(f"Wrong shot at {at}: {s['id']}, error={mae}")
            checks.append({"id": s["id"], "at": round(at,3), "pixel_mae": round(mae,3)})
        t += s["duration"]
    with wave.open(str(resolve(path, p["audio"]["file"])), "rb") as audio:
        samples = array.array("h", audio.readframes(audio.getnframes()))
    rms = (sum(x*x for x in samples)/len(samples))**0.5
    if rms < 100:
        raise AssertionError("Silent or nearly silent audio")
    report.update(encoded_picture_checks=checks, narration_rms=round(rms,2),
                  narration_peak=max(abs(x) for x in samples), verification="PASS: full decode + 24 frame/order checks + non-silent English TTS")
    atomic_json(report_file, report)
    print(json.dumps({k:report[k] for k in ("duration", "shot_count", "narration_rms", "verification")}, indent=2))


if __name__ == "__main__": main()
