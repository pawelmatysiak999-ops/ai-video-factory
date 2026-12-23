from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid
import wave

from PIL import Image
from .store import fingerprint, now, relative, resolve, save_project


def ffmpeg():
    custom = os.environ.get("AI_VIDEO_FFMPEG")
    if custom:
        return str(Path(custom).resolve())
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def run_ffmpeg(args, timeout=180, log=None, cwd=None):
    cmd = [ffmpeg(), "-hide_banner", "-nostdin", "-y", *map(str, args)]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags, cwd=cwd)
    if log:
        Path(log).write_text(result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError("FFmpeg: " + result.stderr[-2400:])
    return result


def wav_duration(file):
    with wave.open(str(file), "rb") as w:
        return w.getnframes() / w.getframerate()


def join_wav(files, target):
    with wave.open(str(target), "wb") as out:
        params = None
        for file in files:
            with wave.open(str(file), "rb") as source:
                current = (source.getnchannels(), source.getsampwidth(), source.getframerate())
                if params is None:
                    params = current
                    out.setnchannels(current[0]); out.setsampwidth(current[1]); out.setframerate(current[2])
                if current != params:
                    raise ValueError("Niezgodne parametry fragmentów narracji.")
                while data := source.readframes(65536):
                    out.writeframesraw(data)


def script_hash(project):
    return fingerprint("\n".join(s["narration"] for s in project["shots"]))


def import_narration(path, project, source, boundaries=None):
    if not project["shots"]:
        raise ValueError("Najpierw utwórz ujęcia.")
    target = path / "audio" / f"import_{uuid.uuid4().hex[:8]}.wav"
    run_ffmpeg(["-i", source, "-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", target])
    duration = wav_duration(target)
    if not math.isfinite(duration) or duration <= 0.1:
        raise ValueError("Nagranie jest puste.")
    if boundaries is None:
        weights = [max(1, len(s["narration"].split())) for s in project["shots"]]
        total = sum(weights)
        durations = [duration*w/total for w in weights]
        sync = "estimated-by-word-count"
    else:
        if len(boundaries) != len(project["shots"]) + 1:
            raise ValueError("Podaj N+1 granic: 0, kolejne zmiany ujęć i koniec nagrania.")
        if any(not math.isfinite(x) for x in boundaries) or abs(boundaries[0]) > 0.01 or abs(boundaries[-1] - duration) > 0.1 or any(b <= a for a, b in zip(boundaries, boundaries[1:])):
            raise ValueError(f"Granice muszą rosnąć od 0 do {duration:.3f} s.")
        boundaries[-1] = duration
        durations = [b-a for a, b in zip(boundaries, boundaries[1:])]
        sync = "manual-boundaries"
    for shot, dur in zip(project["shots"], durations):
        shot.update(duration=dur, audio=None)
    project["audio"] = {"file": relative(path, target), "duration": duration, "provider": "import", "sync": sync, "script_hash": script_hash(project)}
    save_project(path, project)
    return target


def write_srt(path, shots):
    def stamp(t):
        ms = round(t*1000)
        return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
    lines, t = [], 0.0
    for i, shot in enumerate(shots, 1):
        lines.append(f"{i}\n{stamp(t)} --> {stamp(t+shot['duration'])}\n{shot['narration']}\n")
        t += shot["duration"]
    path.write_text("\n".join(lines), encoding="utf-8")


def export_video(path, project, progress=None):
    if project.get("style_test_only") and not project.get("production_approved"):
        raise ValueError("To test czterech kadrów. Film można eksportować dopiero po zatwierdzeniu stylu i przejścia do produkcji.")
    shots = project["shots"]
    audio = project.get("audio")
    if not shots or not audio:
        raise ValueError("Potrzebne są gotowe ujęcia i narracja.")
    if audio["script_hash"] != script_hash(project):
        raise ValueError("Scenariusz zmienił się po nagraniu. Wygeneruj lub importuj narrację ponownie.")
    if any(s["status"] != "ready" or not s["image"] for s in shots):
        raise ValueError("Wszystkie ujęcia muszą mieć status ready. Skomponuj zmienione ujęcia.")
    if any(not math.isfinite(s["duration"]) or s["duration"] <= 0 for s in shots):
        raise ValueError("Każde ujęcie musi mieć dodatni, skończony czas.")
    duration = wav_duration(resolve(path, audio["file"]))
    if abs(sum(s["duration"] for s in shots) - duration) > 0.12:
        raise ValueError("Czasy ujęć nie sumują się do długości narracji.")
    # Copy one normalized still at a time. No 120 simultaneous decoders / VRAM use.
    ident = uuid.uuid4().hex[:8]
    staging = path / "exports" / ("render_" + ident)
    staging.mkdir()
    lines = ["ffconcat version 1.0"]
    is_test = any(s["is_test"] for s in shots)
    for i, shot in enumerate(shots):
        source = resolve(path, shot["image"])
        target = staging / f"frame_{i:04}.png"
        with Image.open(source) as image:
            native_size = image.size
            if native_size == (1280, 720):
                image.convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS).save(target)
            elif native_size != (1920, 1080):
                raise ValueError("Eksport obsługuje kadry 1280×720 lub 1920×1080.")
        if native_size == (1920, 1080):
            shutil.copyfile(source, target)
        # Integer 30fps boundaries; cumulative rounding avoids drift at 120 shots.
        start = round(sum(s["duration"] for s in shots[:i]) * 30)
        end = round(sum(s["duration"] for s in shots[:i+1]) * 30)
        lines.extend([f"file '{target.name}'", "option framerate 30", f"duration {(end-start)/30:.9f}"])
        if progress:
            progress((i+1)/(len(shots)+1), f"Przygotowanie {shot['id']}")
    lines.extend([f"file 'frame_{len(shots)-1:04}.png'", "option framerate 30"])
    playlist = staging / "stills.ffconcat"
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    name = ("TEST_" if is_test else "FILM_") + ident + ".mp4"
    target = path / "exports" / name
    partial = target.with_name(target.stem + ".partial.mp4")
    args = ["-f", "concat", "-safe", "0", "-i", playlist.name, "-i", os.path.relpath(resolve(path, audio["file"]), staging),
            "-map", "0:v:0", "-map", "1:a:0", "-vf", "fps=30,format=yuv420p", "-t", f"{duration:.6f}",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "20", "-threads", "4",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
            "-metadata", "title=" + ("TEST - temporary artwork" if is_test else project["topic"]), os.path.relpath(partial, staging)]
    run_ffmpeg(args, timeout=max(300, duration*6), log=staging / "ffmpeg.log", cwd=staging)
    partial.replace(target)
    write_srt(target.with_suffix(".srt"), shots)
    entry = {"file": relative(path, target), "duration": duration, "is_test": is_test,
             "created_at": now(), "resolution": "1920x1080", "fps": 30, "audio_sync": audio["sync"],
             "script_hash": script_hash(project), "shots": [
                 {**{k: s[k] for k in ("id", "image", "duration", "seed", "is_test")},
                  "prompt": (s.get("image_metadata") or {}).get("prompt", s["prompt"])}
                 for s in shots]}
    from .store import atomic_json
    atomic_json(target.with_suffix(".json"), entry)
    project["exports"].append(entry)
    save_project(path, project)
    if progress:
        progress(1.0, "Film gotowy")
    return target


def inspect_video(file, decode=False):
    """FFmpeg itself works even when ffprobe is not present in the portable build."""
    result = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(file)], capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = result.stderr
    match = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    duration = int(match[1])*3600 + int(match[2])*60 + float(match[3]) if match else None
    if decode:
        run_ffmpeg(["-v", "error", "-xerror", "-i", file, "-f", "null", "-"], timeout=300)
    return {"duration": duration, "has_1080p": "1920x1080" in text, "h264": "Video: h264" in text, "aac": "Audio: aac" in text, "details": text}
