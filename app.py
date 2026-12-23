from pathlib import Path
import json
import math
import re
import secrets
import subprocess
import uuid

from PIL import Image
import streamlit as st

from ai_video_factory import __version__
from ai_video_factory.assets import add_asset, create_test_library
from ai_video_factory.comfy import BACKGROUND_CHECKPOINTS, ComfyClient
from ai_video_factory.flux_klein import FLUX_ACTIONS, FLUX_CHECKPOINT, MAX_CHARACTER_REFS, MAX_PROP_REFS, scene_description
from ai_video_factory.media import export_video, ffmpeg, import_narration
from ai_video_factory.narration import narrate
from ai_video_factory.planner import draft_story, generate_ollama, plan, timing_warnings, words
from ai_video_factory.service import compose_selected, create_demo, generate_selected
from ai_video_factory.store import (ROOT, asset_by_id, config, create_project, invalidate_audio,
    list_projects, load_project, project_lock, project_settings, resolve, save_config, save_project)

st.set_page_config(page_title="AI Video Factory", page_icon="🎬", layout="wide")
st.title("AI Video Factory")
st.caption(f"Lokalne studio ilustracji i narracji • prototyp {__version__} • bez płatnych API")


def notify_errors(errors):
    for error in errors:
        st.error(error)
    if not errors:
        st.success("Gotowe. Zapisano wyniki w projekcie.")


def do_job(path, job):
    try:
        with project_lock(path):
            p = load_project(path)
            bar = st.progress(0, text="Rozpoczynanie…")
            result = job(p, lambda v, text: bar.progress(min(1.0, float(v)), text=text))
            st.success("Zadanie zakończone.")
            return result
    except Exception as exc:
        st.error(str(exc))
        return None


def select_project():
    st.session_state["active_project"] = st.session_state["project_picker"]


with st.sidebar:
    st.header("Projekty")
    entries = list_projects()
    paths = [str(path) for path, p in entries]
    if paths:
        labels = {str(path): f"{index}. {project['topic']}" for index, (path, project) in enumerate(entries, 1)}
        active = st.session_state.get("active_project")
        if active not in paths:
            active = paths[0]
        if st.session_state.get("project_picker") != active:
            st.session_state["project_picker"] = active
        st.session_state["active_project"] = st.selectbox(
            "Otwórz projekt", paths, key="project_picker", format_func=labels.get, on_change=select_project
        )
    if st.button("Nowe demo · 60 s / 12 ujęć", width="stretch"):
        path, project = create_demo()
        st.session_state["active_project"] = str(path)
        st.rerun()
    with st.expander("Nowy film"):
        with st.form("new_project"):
            topic = st.text_input("Temat filmu", "A robot learns to grow a garden")
            seconds = st.number_input("Docelowy czas w sekundach", min_value=10, max_value=3600, value=630, step=10)
            if st.form_submit_button("Utwórz projekt"):
                if topic.strip():
                    path, project = create_project(topic.strip(), int(seconds))
                    st.session_state["active_project"] = str(path)
                    st.rerun()
    st.divider()
    st.caption("Uruchamianie: python -m streamlit run app.py\n\nWszystkie projekty zapisują się automatycznie na tym komputerze.")

if not st.session_state.get("active_project"):
    st.info("Zacznij od przycisku „Nowe demo” po lewej.")
    st.stop()

path = Path(st.session_state["active_project"])
p = load_project(path)
if "refresh_script" in st.session_state:
    st.session_state["script_" + p["id"]] = st.session_state.pop("refresh_script")
cfg = config()
settings = project_settings(p, cfg)
language = settings["language"]
use_flux = settings["checkpoint"] == FLUX_CHECKPOINT and not p.get("art_profile_id")
st.subheader(p["topic"])
cols = st.columns(4)
cols[0].metric("Cel", f"{p['target_seconds']} s")
cols[1].metric("Ujęcia", len(p["shots"]))
cols[2].metric("Gotowe obrazy", sum(s["status"] == "ready" for s in p["shots"]))
cols[3].metric("Narracja", f"{p['audio']['duration']:.1f} s" if p.get("audio") else "brak")
tabs = st.tabs(["1 · Scenariusz", "2 · Biblioteka", "3 · Ujęcia i grafiki", "4 · Narracja", "5 · Eksport", "6 · Ustawienia", "7 · Styl i pozy"])

with tabs[0]:
    st.write(f"Język projektu · {language}. Wklej własny tekst lub użyj lokalnej Ollamy.")
    methods = ["Krótki szkic offline", "Lokalna Ollama"] if language.split("-")[0].lower() == "en" else ["Lokalna Ollama"]
    method = st.radio("Źródło nowego scenariusza", methods, horizontal=True)
    if len(methods) > 1:
        st.caption("Szkic offline to krótki angielski szablon. Dłuższe scenariusze: własny tekst lub Ollama.")
    key = "script_" + p["id"]
    if key not in st.session_state:
        st.session_state[key] = p["script"]
    if st.button("Utwórz szkic scenariusza"):
        try:
            with st.spinner("Pisanie…"):
                if method == "Krótki szkic offline":
                    generated = draft_story(p["topic"])
                else:
                    generated = generate_ollama(p["topic"], p["target_seconds"], cfg["ollama_url"],
                                                settings["ollama_model"], language)
            st.session_state[key] = generated
        except Exception as exc:
            st.error(str(exc))
    text = st.text_area("Narracja po angielsku" if language == "en" else f"Tekst narracji ({language})", height=300, key=key)
    count_default = len(p["shots"]) or max(1, min(200, round(p["target_seconds"]/5.6)))
    count = st.number_input("Liczba ujęć", 1, 300, count_default)
    st.caption(f"{len(words(text))} słów • orientacyjnie {len(words(text))/135*60:.0f} s naturalnej narracji. Film 10–11 min: 105–120 ujęć i około 1350–1500 słów.")
    replace = st.checkbox("Zastąp istniejący podział (stare pliki zostaną na dysku)") if p["shots"] else True
    if st.button("Zapisz scenariusz i podziel na ujęcia", disabled=not replace):
        try:
            if p.get("style_test_only"):
                raise ValueError("To projekt oceny czterech kadrów. Edytuj tekst każdego kadru w Ujęciach; nowy pełny podział utwórz w osobnym projekcie po zatwierdzeniu kierunku.")
            with project_lock(path):
                p["shots"] = plan(text, p["target_seconds"], int(count), visual_style=settings["visual_style"])
                p.update(script=text, script_source="user-edited", audio=None)
                save_project(path, p)
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
    for warning in timing_warnings(p):
        st.warning(warning)

with tabs[1]:
    st.write("Postacie PNG służą do kompozycji ujęć. Zatwierdzone portrety, rekwizyty i miejsca mogą sterować pełnym kadrem FLUX.")
    if st.button("Dodaj tymczasową bibliotekę TEST (Nori + 3 tła + sadzonka)"):
        with project_lock(path):
            create_test_library(path, p)
        st.rerun()
    with st.form("asset_import_" + p["id"], clear_on_submit=True):
        name = st.text_input("Nazwa elementu")
        asset_types = {"character": "Postać PNG z przezroczystością", "background": "Tło",
                       "prop": "Rekwizyt PNG z przezroczystością", "character_reference": "Referencja postaci",
                       "prop_reference": "Referencja rekwizytu", "location_reference": "Referencja miejsca"}
        kind = st.selectbox("Typ", list(asset_types), format_func=asset_types.get)
        uploaded = st.file_uploader("Plik ilustracji", type=["png", "jpg", "jpeg", "webp"])
        visual_traits = st.text_input("Cechy referencji do zachowania (opcjonalnie)", placeholder="Np. turkusowa obudowa i jeden mosiężny króciec")
        test_asset = st.checkbox("To ilustracja tymczasowa / testowa")
        if st.form_submit_button("Dodaj do biblioteki"):
            try:
                if uploaded is None or not name.strip():
                    raise ValueError("Wpisz nazwę i wybierz plik.")
                with project_lock(path), Image.open(uploaded) as image:
                    metadata = {"visual_traits": visual_traits.strip()} if kind.endswith("_reference") and visual_traits.strip() else None
                    add_asset(path, load_project(path), image, name, kind, "user-import", is_test=test_asset, metadata=metadata)
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
    asset_page = st.number_input("Strona biblioteki (po 9 elementów)", 1, max(1, math.ceil(len(p["library"])/9)), 1)
    for row_start in range((asset_page-1)*9, min(asset_page*9, len(p["library"])), 3):
        row = st.columns(3)
        for col, asset in zip(row, p["library"][row_start:row_start+3]):
            with col:
                st.image(str(resolve(path, asset["file"])), width=260)
                st.write(asset["name"])
                st.caption(f"{asset_types.get(asset['kind'], asset['kind'])} • {'TEST' if asset['is_test'] else asset['source']} • {'zatwierdzony' if asset['approved'] else 'oczekuje'}")
                if st.button("Cofnij zatwierdzenie" if asset["approved"] else "Zatwierdź", key="approve_"+asset["id"]):
                    with project_lock(path):
                        asset["approved"] = not asset["approved"]
                        if not asset["approved"]:
                            for s in p["shots"]:
                                if asset["id"] in [s.get("background_asset_id"), s.get("character_asset_id"), *s.get("prop_asset_ids", [])]:
                                    s["status"] = "needs_composition"
                        save_project(path, p)
                    st.rerun()
    st.caption("Wygenerowane tła trafiają tutaj do zatwierdzenia. Własne PNG można importować; profil Quiet Lines ma wspólną definicję postaci i cztery edytowalne pozy w zakładce Styl i pozy.")

with tabs[2]:
    shots = p["shots"]
    if not shots:
        st.info("Najpierw zapisz i podziel scenariusz.")
    else:
        ids = [s["id"] for s in shots]
        selected = st.multiselect("Ujęcia do operacji seryjnej", ids, default=ids, key="batch_"+p["id"])
        assets = {kind: [a for a in p["library"] if a["kind"] == kind and a["approved"]] for kind in ("character", "background", "prop")}
        def asset_name(ident):
            a = asset_by_id(p, ident)
            return a["name"] if a else "— brak —"
        if not use_flux:
            with st.expander("Przypisz elementy do zaznaczonych ujęć"):
                char = st.selectbox("Postać dla zaznaczonych", [None]+[a["id"] for a in assets["character"]], format_func=asset_name)
                bg = st.selectbox("Wspólne tło (opcjonalnie)", [None]+[a["id"] for a in assets["background"]], format_func=asset_name)
                if st.button("Przypisz wybrane elementy"):
                    with project_lock(path):
                        for s in shots:
                            if s["id"] in selected:
                                if char: s["character_asset_id"] = char
                                if bg: s["background_asset_id"] = bg
                                s["status"] = "needs_composition"
                        save_project(path, p)
                    st.rerun()
        c1, c2 = st.columns(2)
        with c1:
            if use_flux:
                st.caption("Przed generowaniem uruchom lokalny serwer ComfyUI dla FLUX. Referencje postaci wybierzesz w Ustawieniach projektu.")
            elif st.button("Skomponuj zaznaczone z biblioteki", disabled=not selected, width="stretch"):
                errors = do_job(path, lambda current, cb: compose_selected(path, current, selected, cb))
                if errors is not None: notify_errors(errors)
                p = load_project(path)
                shots = p["shots"]
        with c2:
            fresh_seed = st.checkbox("Nowe losowe seedy przy generowaniu", value=True)
            render_label = "Generuj zaznaczone pełne kadry · FLUX" if use_flux else "Generuj zaznaczone tła · ComfyUI"
            if st.button(render_label, disabled=not selected, width="stretch"):
                def generate_job(current, cb):
                    if fresh_seed:
                        for s in current["shots"]:
                            if s["id"] in selected:
                                s["seed"] = secrets.randbelow(2**32)
                                s["comfy_job"] = None
                        save_project(path, current)
                    return generate_selected(path, current, selected, cfg, cb)
                errors = do_job(path, generate_job)
                if errors is not None: notify_errors(errors)
                if not use_flux:
                    st.info("W profilu Quiet Lines kadry zapisują się jako warianty do oceny. W dotychczasowym trybie zatwierdź tła w Bibliotece i skomponuj ujęcia. Po timeout wyłącz nowe seedy, aby odebrać to samo zadanie.")
                p = load_project(path)
                shots = p["shots"]
        st.caption("Generowanie jest sekwencyjne (batch=1). Każde ujęcie zapisuje się osobno. Wybranie jednego ID zmienia wyłącznie to ujęcie.")
        shot_id = st.selectbox("Edytuj ujęcie", ids)
        shot = next(s for s in shots if s["id"] == shot_id)
        left, right = st.columns([1.1, 1])
        with left:
            if shot.get("image"):
                st.image(str(resolve(path, shot["image"])), width="stretch")
            st.write(f"Status: **{shot['status']}** • {shot['duration']:.2f} s • {'TEST' if shot['is_test'] else 'ilustracja'}")
            if shot.get("error"): st.error(shot["error"])
            st.caption(f"Historia obrazów: {len(shot['history'])}; pliki poprzednich wersji zachowane.")
        with right, st.form("shot_editor_"+p["id"]+shot_id+("_flux" if use_flux else "")):
            line = st.text_area("Tekst narracji ujęcia", shot["narration"])
            visual = st.text_area("Opis wizualny / notatka", shot["visual_note"])
            seed = st.number_input("Seed", 0, 2**32-1, int(shot["seed"]))
            if use_flux:
                scene = st.text_area("Opis pełnego kadru FLUX", scene_description(shot), height=120)
                action_choices = ["", *FLUX_ACTIONS]
                action = shot.get("flux_action", "")
                action = st.selectbox("Akcja bohatera", action_choices,
                                      index=action_choices.index(action) if action in action_choices else 0,
                                      format_func=lambda key: FLUX_ACTIONS[key][0] if key else "Z opisu kadru")
                detail = st.text_input("Szczegół akcji", shot.get("flux_action_detail", ""),
                                       placeholder="Np. prawą ręką trzyma klucz na dolnej nakrętce")
                prop_opts = [a["id"] for a in p["library"] if a["approved"] and a["kind"] in {"prop", "prop_reference"}]
                props = st.multiselect("Referencje rekwizytów", prop_opts,
                                       default=[a for a in shot.get("prop_reference_ids", []) if a in prop_opts][:MAX_PROP_REFS],
                                       max_selections=MAX_PROP_REFS, format_func=asset_name)
                place_opts = [None] + [a["id"] for a in p["library"] if a["approved"] and a["kind"] == "location_reference"]
                place = shot.get("location_reference_id")
                place = st.selectbox("Referencja miejsca", place_opts,
                                     index=place_opts.index(place) if place in place_opts else 0, format_func=asset_name)
                changes = {"scene_prompt": scene.strip(), "prop_reference_ids": props, "location_reference_id": place,
                           "flux_action": action, "flux_action_detail": detail.strip(), "status": "planned"}
            else:
                prompt = st.text_area("Prompt TŁA (bez bohatera; po angielsku)", shot["prompt"], height=120)
                char_opts = [None]+[a["id"] for a in assets["character"]]
                char_index = char_opts.index(shot.get("character_asset_id")) if shot.get("character_asset_id") in char_opts else 0
                char_one = st.selectbox("Postać", char_opts, index=char_index, format_func=asset_name)
                bg_opts = [None]+[a["id"] for a in assets["background"]]
                bg_index = bg_opts.index(shot.get("background_asset_id")) if shot.get("background_asset_id") in bg_opts else 0
                bg_one = st.selectbox("Tło", bg_opts, index=bg_index, format_func=asset_name)
                prop_opts = [a["id"] for a in assets["prop"]]
                props = st.multiselect("Rekwizyty", prop_opts, default=[a for a in shot.get("prop_asset_ids", []) if a in prop_opts], format_func=asset_name)
                x = st.slider("Pozycja bohatera", 0.15, 0.85, float(shot["character_x"]), step=0.01)
                scale = st.slider("Wysokość bohatera", 0.3, 0.85, float(shot["character_scale"]), step=0.01)
                changes = {"prompt": prompt, "character_asset_id": char_one, "background_asset_id": bg_one,
                           "prop_asset_ids": props, "character_x": x, "character_scale": scale, "status": "needs_composition"}
            if st.form_submit_button("Zapisz zmiany ujęcia"):
                if not line.strip():
                    st.error("Tekst narracji nie może być pusty.")
                    st.stop()
                with project_lock(path):
                    if line != shot["narration"]:
                        invalidate_audio(p)
                    shot.update(narration=line, visual_note=visual, seed=int(seed), comfy_job=None, **changes)
                    p["script"] = "\n".join(s["narration"] for s in shots)
                    save_project(path, p)
                st.session_state["refresh_script"] = p["script"]
                st.rerun()
        st.dataframe([{k:s[k] for k in ("id", "duration", "status", "seed", "is_test", "narration")} for s in shots], width="stretch", hide_index=True)
        page = st.number_input("Strona podglądu (po 12 ujęć)", 1, max(1, math.ceil(len(shots)/12)), 1)
        gallery = shots[(page-1)*12:page*12]
        for i in range(0, len(gallery), 3):
            for col, s in zip(st.columns(3), gallery[i:i+3]):
                if s.get("image"):
                    col.image(str(resolve(path, s["image"])), caption=f"{s['id']} · {s['duration']:.1f} s", width="stretch")

with tabs[3]:
    st.write("Bezpłatny głos Windows nagrywa każdy fragment osobno. Długość nagrania wyznacza dokładną zmianę ilustracji.")
    fit = st.checkbox("Dopasuj tempo do docelowego czasu (w bezpiecznym zakresie)", value=True)
    rate = st.slider("Prędkość głosu Windows", -3, 3, 0)
    tts_label = "Wygeneruj angielską narrację Windows" if language == "en" else f"Wygeneruj narrację Windows ({language})"
    if st.button(tts_label, disabled=not p["shots"]):
        do_job(path, lambda current, cb: narrate(path, current, fit_to_target=fit, rate=rate, progress=cb))
        p = load_project(path)
    if p.get("audio"):
        st.audio(str(resolve(path, p["audio"]["file"])))
        st.caption(f"Synchronizacja: {p['audio']['sync']} • dostawca: {p['audio']['provider']}")
    with st.expander("Import narracji WAV / MP3 / M4A / FLAC"):
        audio_file = st.file_uploader("Gotowa narracja", type=["wav", "mp3", "m4a", "flac"])
        boundaries = st.text_area("Opcjonalnie granice ujęć w sekundach (JSON)", placeholder="[0, 5.2, 10.1, ..., 60.0]")
        st.caption("Bez granic aplikacja szacuje zmiany według liczby słów. To przybliżenie — dla dokładnej synchronizacji podaj N+1 granic albo użyj fragmentów TTS.")
        if st.button("Importuj i dopasuj ujęcia", disabled=not p["shots"]):
            try:
                if audio_file is None: raise ValueError("Wybierz nagranie.")
                marks = [float(x) for x in json.loads(boundaries)] if boundaries.strip() else None
                source = path / "audio" / ("upload_" + uuid.uuid4().hex[:8] + Path(audio_file.name).suffix.lower())
                source.write_bytes(audio_file.getvalue())
                with project_lock(path):
                    import_narration(path, p, source, marks)
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
    st.info("ElevenLabs: przygotowany interfejs dostawcy; integracja wyłączona. Aplikacja nie pobiera kluczy ani nie wysyła tekstu do płatnych usług.")

with tabs[4]:
    if p.get("style_test_only") and not p.get("production_approved"):
        st.warning("Projekt obejmuje cztery kadry testowe. Film wymaga zatwierdzenia kierunku w zakładce Styl i pozy.")
    if any(s["is_test"] for s in p["shots"]):
        st.warning("Ten projekt zawiera tymczasowe ilustracje. Eksport będzie oznaczony TEST w obrazie, nazwie pliku i metadanych.")
    for warning in timing_warnings(p): st.warning(warning)
    if p.get("audio") and p["audio"]["sync"] == "estimated-by-word-count":
        st.warning("Import ma orientacyjne czasy zmian obrazu. W Narracji możesz podać dokładne granice ujęć.")
    if st.button("Eksportuj MP4 · 1920×1080 · 30 fps", type="primary", disabled=not p["shots"]):
        output = do_job(path, lambda current, cb: export_video(path, current, cb))
        if output: st.success(f"Zapisano: {output}")
        p = load_project(path)
    if p["exports"]:
        last = p["exports"][-1]
        movie = resolve(path, last["file"])
        st.video(str(movie))
        st.code(str(movie), language=None)
        st.caption("MP4 + plik napisów SRT + manifest JSON. Eksport jest zapisem bieżących wersji ujęć; późniejsze zmiany nie modyfikują wcześniejszych filmów.")
        if st.button("Otwórz folder z filmem"):
            import os
            os.startfile(str(movie.parent))
    st.caption(f"Projekt i wszystkie pliki: {path}")

with tabs[5]:
    st.subheader("Ustawienia tego projektu")
    with st.form("project_settings_" + p["id"]):
        project_topic = st.text_input("Temat projektu", p["topic"])
        project_language = st.text_input("Kod języka narracji", language, help="Np. pl, en, en-GB, es lub ja.")
        visual_style = st.text_area("Opis stylu nowych ujęć", settings["visual_style"],
                                    placeholder="Np. clean 2D cartoon, black outlines, muted colors")
        if p.get("art_profile_id"):
            st.caption("Checkpoint tego projektu pochodzi z profilu referencyjnego w zakładce Styl i pozy.")
            project_checkpoint = settings["checkpoint"]
            character_refs = settings.get("character_reference_ids", [])
        else:
            choices = list(dict.fromkeys([*BACKGROUND_CHECKPOINTS, FLUX_CHECKPOINT, settings["checkpoint"]]))
            project_checkpoint = st.selectbox("Checkpoint projektu", choices, index=choices.index(settings["checkpoint"]))
            portraits = {a["id"]: a["name"] for a in p["library"] if a["kind"] == "character_reference" and a["approved"]}
            character_refs = st.multiselect("Referencje postaci dla FLUX", list(portraits),
                                            default=[ref for ref in settings.get("character_reference_ids", []) if ref in portraits][:MAX_CHARACTER_REFS],
                                            max_selections=MAX_CHARACTER_REFS, format_func=portraits.get)
        project_ollama = st.text_input("Model Ollama projektu", settings["ollama_model"])
        if st.form_submit_button("Zapisz ustawienia projektu"):
            if not project_topic.strip() or not re.fullmatch(r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*", project_language.strip()):
                st.error("Podaj temat oraz poprawny kod języka, np. pl lub en-GB.")
            else:
                try:
                    with project_lock(path):
                        current = load_project(path)
                        current["topic"] = project_topic.strip()
                        current["settings"] = project_settings(current, cfg) | {
                            "language": project_language.strip(),
                            "visual_style": visual_style.strip(),
                            "checkpoint": project_checkpoint,
                            "ollama_model": project_ollama.strip(),
                            "character_reference_ids": character_refs,
                        }
                        save_project(path, current)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
    st.caption("Portrety referencyjne są w Bibliotece. Narracja Windows wymaga zainstalowanego głosu dla wybranego języka.")
    st.subheader("Połączenia lokalne i domyślne ustawienia")
    st.write("ComfyUI generuje po jednym obrazie. FLUX zapisuje pełne kadry 1280×720.")
    with st.form("config"):
        comfy_url = st.text_input("Lokalne API ComfyUI", cfg["comfy_url"])
        checkpoint = st.text_input("Domyślny checkpoint", cfg["checkpoint"])
        ollama_url = st.text_input("Lokalne API Ollama", cfg["ollama_url"])
        model = st.text_input("Domyślny model Ollama (opcjonalnie)", cfg["ollama_model"])
        timeout = st.number_input("Maks. oczekiwanie na ujęcie (s)", 30, 3600, cfg["comfy_timeout"])
        if st.form_submit_button("Zapisz ustawienia"):
            from ai_video_factory.store import local_url
            try:
                cfg.update(comfy_url=local_url(comfy_url), checkpoint=checkpoint, ollama_url=local_url(ollama_url), ollama_model=model, comfy_timeout=timeout)
                save_config(cfg)
                st.success("Zapisano.")
            except Exception as exc: st.error(str(exc))
    if st.button("Sprawdź ComfyUI i domyślny model"):
        try:
            ComfyClient(cfg["comfy_url"]).check(cfg["checkpoint"])
            st.success("ComfyUI odpowiada i ma wymagany checkpoint.")
        except Exception as exc: st.warning(str(exc))
    if st.button("Wykryj lokalne ComfyUI automatycznie"):
        found = False
        for address in dict.fromkeys([cfg["comfy_url"], "http://127.0.0.1:8188", "http://127.0.0.1:8000"]):
            try:
                client = ComfyClient(address)
                client.call("/system_stats", timeout=1.5)
                cfg["comfy_url"] = address
                save_config(cfg)
                found = True
                try:
                    client.check(cfg["checkpoint"])
                    st.success(f"Połączono z {address}; model jest dostępny.")
                except Exception as exc:
                    st.warning(f"API działa pod {address}. {exc}")
                break
            except Exception:
                continue
        if not found:
            st.warning("Lokalne ComfyUI jeszcze nie odpowiada. Dokończ jego instalację i uruchom lokalny serwer w Comfy Desktop.")
        st.caption("Instrukcja instalacji ComfyUI znajduje się w README.md.")
    st.caption("FFmpeg: " + ffmpeg())
    st.caption("Ollama jest opcjonalna, wyłącza model po scenariuszu (keep_alive=0), aby zwolnić VRAM dla ComfyUI.")

with tabs[6]:
    from ai_video_factory.ui_style import render_style_tab
    render_style_tab(st,path,p,cfg,do_job,notify_errors)
