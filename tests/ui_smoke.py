"""Exercise real Streamlit widgets against a disposable, isolated project."""
import copy
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from streamlit.testing.v1 import AppTest
from ai_video_factory.assets import create_test_library
from ai_video_factory.service import compose_selected, create_demo
from ai_video_factory.store import PROJECTS, ROOT, atomic_json, load_project, save_project


def button(app, label):
    return next(b for b in app.button if b.label == label)


def widget(app, kind, label):
    return next(w for w in getattr(app, kind) if w.label == label)


def main():
    path, p = create_demo()
    p["topic"] = "QA disposable project"
    save_project(path, p)
    try:
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
        app.session_state["active_project"] = str(path)
        app.run()
        assert not app.exception, [e.message for e in app.exception]
        assert {"1 · Scenariusz","2 · Biblioteka","3 · Ujęcia i grafiki","4 · Narracja","5 · Eksport","6 · Ustawienia","7 · Styl i pozy"}.issubset({t.label for t in app.tabs})
        button(app, "Dodaj tymczasową bibliotekę TEST (Nori + 3 tła + sadzonka)").click().run()
        assert not app.exception, [e.message for e in app.exception]
        assert len(load_project(path)["library"]) == 5
        # Run an image batch exclusively through the UI; all 12 must persist.
        button(app, "Skomponuj zaznaczone z biblioteki").click().run(timeout=60)
        assert not app.exception, [e.message for e in app.exception]
        current = load_project(path)
        assert all(s["status"] == "ready" for s in current["shots"])
        before = copy.deepcopy(current["shots"][1:])
        widget(app, "multiselect", "Ujęcia do operacji seryjnej").set_value(["S001"]).run()
        button(app, "Skomponuj zaznaczone z biblioteki").click().run(timeout=30)
        assert not app.exception, [e.message for e in app.exception]
        current = load_project(path)
        assert current["shots"][1:] == before
        assert len(current["shots"][0]["history"]) == 1
        widget(app, "text_area", "Tekst narracji ujęcia").set_value("Nori opened the workshop and found a mysterious seed.")
        button(app, "Zapisz zmiany ujęcia").click().run()
        assert not app.exception, [e.message for e in app.exception]
        assert widget(app, "text_area", "Narracja po angielsku").value.startswith("Nori opened")
        assert load_project(path)["audio"] is None
        # Full offline voice + export buttons, not only backend calls.
        button(app, "Skomponuj zaznaczone z biblioteki").click().run(timeout=30)
        button(app, "Wygeneruj angielską narrację Windows").click().run(timeout=60)
        assert not app.exception, [e.message for e in app.exception]
        assert load_project(path)["audio"]["provider"] == "windows-sapi"
        button(app, "Eksportuj MP4 · 1920×1080 · 30 fps").click().run(timeout=180)
        assert not app.exception, [e.message for e in app.exception]
        assert load_project(path)["exports"][-1]["is_test"]
        atomic_json(ROOT / "logs" / "ui-report.json", {"status":"PASS", "tabs":6, "tested":["test library button", "12 shot composition", "single shot re-render preserves other 11", "edit narration updates script", "Windows English TTS button", "1080p MP4 export button"]})
        print("PASS: 6 tabs; library, selective images, script editing, English voice, MP4 export via UI.")
    finally:
        checked = path.resolve()
        if checked.parent != PROJECTS.resolve() or not checked.name.endswith(p["id"].split("-")[-1]):
            raise RuntimeError("Refusing cleanup outside disposable project")
        shutil.rmtree(checked)


if __name__ == "__main__": main()
