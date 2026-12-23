from __future__ import annotations

import os
import subprocess
import uuid

from .media import join_wav, run_ffmpeg, script_hash, wav_duration
from .store import ROOT, atomic_json, relative, save_project


class NarrationProvider:
    """Extension point: implement synthesize_segments for another provider."""
    name = "abstract"

    def synthesize_segments(self, manifest_path):
        raise NotImplementedError


class WindowsNarrator(NarrationProvider):
    name = "windows-sapi"

    def synthesize_segments(self, manifest_path):
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "narrate.ps1"), "-Manifest", str(manifest_path)]
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError("Narracja Windows: " + result.stderr[-2000:])
        return result.stdout.strip()


class ElevenLabsAdapter(NarrationProvider):
    name = "elevenlabs-disabled"

    def synthesize_segments(self, manifest_path):
        raise RuntimeError("ElevenLabs jest wyłączone. Adapter przygotowano do późniejszej integracji za odrębną zgodą; brak połączeń i opłat.")


def narrate(path, project, fit_to_target=True, voice="Microsoft Zira Desktop", rate=0, provider=None, progress=None):
    if not project["shots"]:
        raise ValueError("Najpierw podziel scenariusz na ujęcia.")
    if any(not s["narration"].strip() for s in project["shots"]):
        raise ValueError("Każde ujęcie musi mieć tekst narracji.")
    provider = provider or WindowsNarrator()
    folder = path / "audio" / uuid.uuid4().hex[:8]
    folder.mkdir()
    language = project.get("settings", {}).get("language", "en")
    manifest = {"voice": voice, "language": language, "rate": rate,
                "shots": [{"file": str(folder / (s["id"] + "_raw.wav")), "text": s["narration"]} for s in project["shots"]]}
    manifest_file = folder / "manifest.json"
    atomic_json(manifest_file, manifest)
    if progress:
        progress(0.05, f"Nagrywanie narracji Windows ({language})…")
    selected = provider.synthesize_segments(manifest_file)
    raw_duration = sum(wav_duration(item["file"]) for item in manifest["shots"])
    factor = raw_duration/project["target_seconds"] if fit_to_target else 1.0
    if not 0.75 <= factor <= 1.35:
        raise ValueError(f"Tekst trwa naturalnie {raw_duration:.1f} s. Dopasowanie do {project['target_seconds']} s zbyt mocno zmieniłoby głos. Wyłącz dopasowanie czasu albo popraw długość tekstu.")
    files, durations = [], []
    for i, (shot, item) in enumerate(zip(project["shots"], manifest["shots"])):
        target = folder / (shot["id"] + ".wav")
        run_ffmpeg(["-i", item["file"], "-af", f"atempo={factor:.9f}", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", target])
        files.append(target)
        durations.append(wav_duration(target))
        if progress:
            progress(0.2 + 0.7*(i+1)/len(manifest["shots"]), shot["id"])
    if fit_to_target:
        # atempo windowing can differ by a few milliseconds per shot; correct only
        # the final segment with silence/trim so the requested total is exact.
        last_duration = project["target_seconds"] - sum(durations[:-1])
        if last_duration <= 0:
            raise ValueError("Nieprawidłowy końcowy czas narracji.")
        corrected = folder / "last_corrected.wav"
        run_ffmpeg(["-i", files[-1], "-af", f"apad,atrim=duration={last_duration:.9f}", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", corrected])
        files[-1] = corrected
        durations[-1] = wav_duration(corrected)
    narration = folder / "narration.wav"
    join_wav(files, narration)
    for shot, file, duration in zip(project["shots"], files, durations):
        shot.update(duration=duration, audio=relative(path, file))
    project["audio"] = {"file": relative(path, narration), "duration": wav_duration(narration), "provider": provider.name,
                        "voice": selected, "sync": "per-shot-audio", "script_hash": script_hash(project), "tempo_factor": factor}
    save_project(path, project)
    if progress:
        progress(1.0, "Narracja i czasy ujęć gotowe")
    return narration
