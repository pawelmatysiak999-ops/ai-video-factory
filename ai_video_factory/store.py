from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ROOT / "projects"
DEFAULT_CONFIG = {
    "comfy_url": "http://127.0.0.1:8188",
    "checkpoint": "sdxl_lightning_4step.safetensors",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "",
    "width": 1280, "height": 720, "fps": 30,
    "comfy_timeout": 300,
}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_local_env():
    """Read simple KEY=value entries without overriding process environment."""
    file = ROOT / ".env"
    if not file.is_file():
        return
    for line in file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key in {"AI_VIDEO_FFMPEG", "AI_VIDEO_COMFY_URL", "AI_VIDEO_OLLAMA_URL", "AI_VIDEO_FLUX_URL"}:
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


load_local_env()


def config():
    return DEFAULT_CONFIG | read_json(ROOT / "config.json", {}) | {
        key: os.environ[env] for key, env in (
            ("comfy_url", "AI_VIDEO_COMFY_URL"),
            ("ollama_url", "AI_VIDEO_OLLAMA_URL"),
            ("flux_url", "AI_VIDEO_FLUX_URL"),
        ) if os.environ.get(env)
    }


def save_config(value):
    atomic_json(ROOT / "config.json", DEFAULT_CONFIG | value)


def project_settings(project, defaults=None):
    defaults = config() if defaults is None else DEFAULT_CONFIG | defaults
    return {
        "language": "en",
        "visual_style": "",
        "checkpoint": defaults["checkpoint"],
        "ollama_model": defaults["ollama_model"],
    } | project.get("settings", {})


def local_url(value: str):
    from urllib.parse import urlsplit
    u = urlsplit(value)
    if u.scheme != "http" or u.hostname not in {"127.0.0.1", "localhost", "::1"} or u.username or u.password or u.query or u.fragment:
        raise ValueError("Dozwolone jest lokalne API HTTP: 127.0.0.1 lub localhost.")
    return value.rstrip("/")


def open_local(req, timeout=15):
    """Call a loopback service without proxies or cross-origin redirects."""
    from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler
    url = req if isinstance(req, str) else req.full_url
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    local_url(f"{parsed.scheme}://{parsed.netloc}")
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            raise ValueError("Przekierowania lokalnego API są wyłączone.")
    return build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout)

def resolve(project: Path, relative: str):
    path = (project / relative).resolve()
    if not path.is_relative_to(project.resolve()):
        raise ValueError("Plik musi znajdować się w katalogu projektu.")
    return path


def relative(project: Path, path: Path):
    return path.resolve().relative_to(project.resolve()).as_posix()


def fingerprint(text: str):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def create_project(topic: str, seconds: int, demo=False, base=PROJECTS):
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:45] or "film"
    path = base / (dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + slug + "-" + uuid.uuid4().hex[:5])
    path.mkdir(parents=True)
    for folder in ("assets", "images", "audio", "exports", "workflows"):
        (path / folder).mkdir()
    p = {"version": 1, "id": path.name, "topic": topic, "target_seconds": seconds,
         "created_at": now(), "updated_at": now(), "demo": demo, "script": "",
         "script_source": "", "shots": [], "audio": None, "exports": [], "library": []}
    p["settings"] = project_settings(p)
    save_project(path, p)
    return path, p


def save_project(path: Path, project: dict):
    project["updated_at"] = now()
    atomic_json(path / "project.json", project)


def load_project(path: Path):
    return read_json(path / "project.json")


def list_projects(base=PROJECTS):
    base.mkdir(exist_ok=True, parents=True)
    result = []
    for file in sorted(base.glob("*/project.json"), reverse=True):
        try:
            p = read_json(file)
            result.append((file.parent, p))
        except (ValueError, OSError):
            continue
    return result


@contextlib.contextmanager
def project_lock(path: Path):
    """Acquire a non-blocking OS lock; the OS releases it on process exit."""
    with (path / ".busy.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Ten projekt jest już przetwarzany w innym oknie.") from exc
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Ten projekt jest już przetwarzany w innym oknie.") from exc
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

def invalidate_audio(project):
    project["audio"] = None
    for shot in project["shots"]:
        shot["audio"] = None


def asset_by_id(project, asset_id):
    return next((a for a in project["library"] if a["id"] == asset_id), None)
