"""Download only the explicitly approved checkpoint. Never installs ComfyUI."""
import hashlib
import json
from pathlib import Path
import shutil
import time
from urllib import request

ROOT = Path(__file__).resolve().parents[1]


def main():
    item = json.loads((ROOT / "scripts" / "comfy-downloads.json").read_text())["model"]
    target = ROOT / "tools" / "checkpoints" / "sdxl_lightning_4step.safetensors"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".safetensors.partial")
    if target.exists():
        if target.stat().st_size == item["size"] and hashlib.file_digest(target.open("rb"), "sha256").hexdigest() == item["sha256"]:
            print(f"Model juz zweryfikowany: {target}", flush=True)
            return
        raise RuntimeError("Istniejacy model ma inna sume; zachowano plik bez nadpisywania.")
    if shutil.disk_usage(target.parent).free < item["size"] + 2_000_000_000:
        raise RuntimeError("Za malo wolnego miejsca na model.")
    start = partial.stat().st_size if partial.exists() else 0
    if start < item["size"]:
        req = request.Request(item["url"], headers={"Range": f"bytes={start}-"} if start else {})
        with request.urlopen(req, timeout=120) as source:
            append = start > 0 and source.status == 206
            if not append: start = 0
            with partial.open("ab" if append else "wb") as out:
                done, last_report = start, time.monotonic()
                while chunk := source.read(8 * 1024 * 1024):
                    out.write(chunk)
                    done += len(chunk)
                    if time.monotonic() - last_report > 8:
                        print(f"SDXL-Lightning: {done/1e9:.2f} / {item['size']/1e9:.2f} GB ({done/item['size']:.0%})", flush=True)
                        last_report = time.monotonic()
    if partial.stat().st_size != item["size"]:
        raise RuntimeError("Niepelny plik. Uruchom ponownie, aby wznowic.")
    print("Weryfikacja SHA-256...", flush=True)
    with partial.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != item["sha256"]:
        raise RuntimeError("Nieprawidlowa suma SHA-256; plik nie zostal aktywowany.")
    partial.replace(target)
    print(f"GOTOWE: {target}\nSHA256: {digest}", flush=True)


if __name__ == "__main__": main()
