from __future__ import annotations

import json
import math
import re
import secrets
from urllib import request

from .store import local_url, open_local

STYLE = "original 2D cartoon background, bold clean outlines, flat colors, limited teal and warm orange palette, simple shapes, cinematic wide composition, no lettering, no people, no characters, empty foreground"
NEGATIVE = "photograph, photorealism, 3d render, text, logo, watermark, people, character, person, face"

DEMO_LINES = [
    "Every morning, Nori repaired clocks in a city without gardens.",
    "One day, the little robot found something no clock needed.",
    "A tiny seed was hiding inside a dusty brass drawer.",
    "Nori carried it upstairs, searching for a patch of sunlight.",
    "The rooftop was empty, except for one old flower pot.",
    "With careful hands, Nori tucked the seed beneath the soil.",
    "Then came water, warm light, and a very long wait.",
    "For three quiet mornings, nothing seemed to happen at all.",
    "Nori nearly gave up. Then a green curl appeared overnight.",
    "The robot shared the seedling with neighbors across the street.",
    "Soon, every rooftop held a little pocket of living green.",
    "Nori still fixed clocks, but now made time for growing.",
]
DEMO_BG = ["workshop", "workshop", "workshop", "rooftop", "rooftop", "rooftop", "rooftop", "rooftop", "garden", "garden", "garden", "workshop"]
BG_PROMPTS = {
    "workshop": "cozy clock repair workshop, wooden workbench, round clocks on teal walls, amber afternoon light, empty foreground",
    "rooftop": "quiet city rooftop, distant simple buildings, empty terracotta flower pot, pale peach sky, soft sunlight, empty foreground",
    "garden": "rooftop community garden, lush green planter boxes, simple distant city skyline, warm sunny sky, empty foreground",
}


def words(text):
    return re.findall(r"\b[\w'-]+\b", text)


def _split_to_count(text: str, count: int):
    """Partition every word exactly once; prefer a sentence boundary nearby."""
    tokens = text.split()
    if not tokens or not words(text):
        raise ValueError("Scenariusz jest pusty.")
    count = min(count, len(tokens))
    out, start = [], 0
    for i in range(count - 1):
        ideal = start + max(1, round((len(tokens) - start) / (count - i)))
        lo, hi = max(start + 1, ideal - 3), min(len(tokens) - (count - i - 1), ideal + 3)
        boundaries = [k for k in range(lo, hi + 1) if re.search(r"[.!?][\"']?$", tokens[k - 1])]
        end = min(boundaries, key=lambda x: abs(x - ideal)) if boundaries else min(ideal, hi)
        out.append(" ".join(tokens[start:end]))
        start = end
    out.append(" ".join(tokens[start:]))
    return out


def plan(text: str, seconds: float, count=None, demo=False, visual_style=""):
    if not 10 <= seconds <= 3600:
        raise ValueError("Czas musi mieścić się w zakresie 10–3600 s.")
    if demo:
        chunks = DEMO_LINES.copy()
    else:
        count = count or (max(105, min(120, round(seconds / 5.6))) if 600 <= seconds <= 660 else max(1, round(seconds / 5.6)))
        chunks = _split_to_count(text, count)
    total = sum(max(1, len(words(c))) for c in chunks)
    shots = []
    for i, line in enumerate(chunks):
        setting = DEMO_BG[i] if demo else ["workshop", "rooftop", "garden"][i % 3]
        shots.append({
            "id": f"S{i+1:03}", "narration": line, "visual_note": line,
            "prompt": (visual_style.strip() or STYLE) + ", " + (BG_PROMPTS[setting] if demo else "environment and symbolic objects for this narration moment: " + line + ". Show the setting and objects only; leave space for a separately composited character"), "negative_prompt": NEGATIVE,
            "seed": secrets.randbelow(2**32), "duration": round(seconds * max(1, len(words(line))) / total, 5),
            "status": "planned", "image": None, "background": None, "background_asset_id": None,
            "character_asset_id": None, "prop_asset_ids": [], "character_x": 0.5, "character_scale": 0.66,
            "audio": None, "is_test": False, "error": "", "history": [], "setting": setting,
        })
    shots[-1]["duration"] += seconds - sum(s["duration"] for s in shots)
    return shots


def timing_warnings(project):
    shots = project["shots"]
    if not shots:
        return []
    warnings = []
    short_or_long = [s["id"] for s in shots if not 4 <= s["duration"] <= 8]
    if short_or_long:
        warnings.append(f"{len(short_or_long)} ujęć poza zakresem 4–8 s. Podziel długie fragmenty lub połącz krótkie.")
    count = len(words(" ".join(s["narration"] for s in shots)))
    pace = count / (project["target_seconds"] / 60)
    if not 110 <= pace <= 175:
        warnings.append(f"Tekst ma {count} słów, czyli {pace:.0f} słów/min docelowego filmu. Celuj w około 130–150 słów/min.")
    return warnings


def generate_ollama(topic: str, seconds: int, url: str, model: str, language="en"):
    if not model.strip():
        raise ValueError("Wybierz zainstalowany model Ollama. Aplikacja nie pobiera modeli automatycznie.")
    payload = {"model": model, "stream": False, "keep_alive": 0,
               "options": {"num_ctx": 8192, "num_predict": math.ceil(seconds / 60 * 240)},
               "prompt": f"Write an original narrated story about: {topic}. Write in the language identified by {language}. Target {round(seconds / 60 * 135)} words. One original character. Clear beginning, escalating problem and satisfying ending. Plain spoken narration only, no headings or stage directions. Avoid copyrighted characters. Do not present invented details as scientific facts."}
    req = request.Request(local_url(url) + "/api/generate", json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with open_local(req, timeout=600) as response:
        text = json.load(response).get("response", "").strip()
    if not text:
        raise ValueError("Ollama zwróciła pusty scenariusz.")
    return text


def draft_story(topic: str):
    """An honest offline starting point, not an LLM or a factual researcher."""
    subject = re.sub(r"[\r\n]", " ", topic).strip()[:180]
    return (
        f"Nori had never understood {subject}. In the little clock workshop, every problem usually had a gear that needed replacing. This one did not. "
        "One morning, a neighbor left a mysterious wooden box at the door. Inside were a blank notebook, a pencil, and a small note: Start by asking one good question. "
        "Nori carried the box to the rooftop. The city below was already busy, but the robot sat still and wrote down the simplest question that came to mind. "
        "The first answer was wrong. So was the second. Instead of hiding the mistakes, Nori drew a circle around each one and tried a smaller experiment. "
        "By sunset, the notebook held more questions than answers. Yet something had changed. The mystery no longer felt like a locked door. It felt like a path. "
        "The next morning, Nori invited the neighbor to look at the notebook. Together, they found one useful idea among all the crossed out lines. "
        "They did not solve everything that day. But when the workshop clock struck noon, Nori was already turning to a fresh page."
    )
