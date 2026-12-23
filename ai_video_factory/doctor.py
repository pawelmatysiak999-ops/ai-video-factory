"""Check the local installation without downloading models or changing files."""
import argparse
import importlib.util
import json
import platform
import subprocess

from .store import config, open_local


def check_dependencies():
    results = []
    for module in ("streamlit", "PIL", "imageio_ffmpeg"):
        available = importlib.util.find_spec(module) is not None
        results.append((available, f"Python module {module}"))
    try:
        from .media import ffmpeg
        executable = ffmpeg()
        subprocess.run([executable, "-version"], capture_output=True, check=True, timeout=10)
        results.append((True, "FFmpeg executable"))
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        results.append((False, f"FFmpeg unavailable ({type(exc).__name__})"))
    return results


def check_services(settings):
    results = []
    for name, key, endpoint in (
        ("ComfyUI", "comfy_url", "/system_stats"),
        ("Ollama", "ollama_url", "/api/tags"),
    ):
        try:
            with open_local(settings[key].rstrip("/") + endpoint, timeout=3) as response:
                data = json.load(response)
            if not isinstance(data, dict):
                raise ValueError("Unexpected response")
            results.append((True, f"{name} responded"))
        except (KeyError, ValueError, OSError) as exc:
            results.append((False, f"{name} unavailable ({type(exc).__name__})"))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--services", action="store_true", help="Also check local ComfyUI and Ollama")
    args = parser.parse_args()
    results = check_dependencies()
    if args.services:
        try:
            results.extend(check_services(config()))
        except (ValueError, OSError) as exc:
            results.append((False, f"Configuration unreadable ({type(exc).__name__})"))
    for ok, message in results:
        print(f"{'OK' if ok else 'FAIL'}  {message}")
    print(f"INFO  Platform: {platform.system()}; Windows speech requires System.Speech.")
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
