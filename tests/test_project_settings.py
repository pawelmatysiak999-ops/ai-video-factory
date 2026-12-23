"""Project isolation through Streamlit, using existing images as import fixtures."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from ai_video_factory.art_direction import PROFILE_ID, profile_path, project_profile, save_profile, verified_references
from ai_video_factory.comfy import workflow
from ai_video_factory.store import ROOT, create_project, list_projects, load_project, resolve, save_project


def widget(app, kind, label):
    return next(element for element in getattr(app, kind) if element.label == label)


class ProjectSettingsTests(unittest.TestCase):
    def test_switch_save_and_reopen_with_distinct_references(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            a, _ = create_project("Ocean", 30, base=base)
            b, legacy = create_project("Ocean", 30, base=base)
            legacy.pop("settings")
            save_project(b, legacy)
            cases = [
                (a, "Historia warsztatu", "pl", "flat ink", "writer-pl", "sd_xl_base_1.0.safetensors", "user_style_01.png"),
                (b, "Underwater life", "en", "soft comic", "writer-en", "sdxl_lightning_4step.safetensors", "user_style_02.png"),
            ]
            with patch("ai_video_factory.store.list_projects", side_effect=lambda: list_projects(base)):
                app = AppTest.from_file(str(ROOT / "app.py"))
                app.session_state["active_project"] = str(a)
                app.run()
                self.assertFalse(app.exception)
                self.assertEqual(len(app.tabs), 7)
                widget(app, "selectbox", "Otwórz projekt").select(str(b)).run()
                self.assertEqual(app.session_state["active_project"], str(b))
                for path, topic, language, style, model, checkpoint, fixture in cases:
                    widget(app, "selectbox", "Otwórz projekt").select(str(path)).run()
                    self.assertEqual(app.session_state["active_project"], str(path))
                    widget(app, "text_input", "Temat projektu").set_value(topic)
                    widget(app, "text_input", "Kod języka narracji").set_value(language)
                    widget(app, "text_area", "Opis stylu nowych ujęć").set_value(style)
                    widget(app, "text_input", "Model Ollama projektu").set_value(model)
                    widget(app, "selectbox", "Checkpoint projektu").select(checkpoint)
                    widget(app, "button", "Zapisz ustawienia projektu").click().run()
                    self.assertFalse(app.exception)
                    self.assertFalse(app.error)
                    data = (profile_path() / "references" / fixture).read_bytes()
                    widget(app, "text_input", "Nazwa elementu").set_value(topic + " · portret")
                    widget(app, "selectbox", "Typ").select("character_reference")
                    widget(app, "file_uploader", "Plik ilustracji").set_value(("portrait.png", data, "image/png"))
                    widget(app, "button", "Dodaj do biblioteki").click().run()
                    self.assertFalse(app.exception)
                    self.assertFalse(app.error)

                reopened = AppTest.from_file(str(ROOT / "app.py")).run()
                fingerprints = set()
                for path, topic, language, style, model, checkpoint, _ in cases:
                    widget(reopened, "selectbox", "Otwórz projekt").select(str(path)).run()
                    self.assertFalse(reopened.exception)
                    self.assertEqual(widget(reopened, "text_input", "Temat projektu").value, topic)
                    self.assertEqual(widget(reopened, "text_input", "Kod języka narracji").value, language)
                    self.assertEqual(widget(reopened, "text_area", "Opis stylu nowych ujęć").value, style)
                    self.assertEqual(widget(reopened, "text_input", "Model Ollama projektu").value, model)
                    self.assertEqual(widget(reopened, "selectbox", "Checkpoint projektu").value, checkpoint)
                    project = load_project(path)
                    self.assertEqual(project["settings"]["checkpoint"], checkpoint)
                    self.assertEqual(len(project["library"]), 1)
                    asset = project["library"][0]
                    self.assertEqual((asset["kind"], asset["name"]), ("character_reference", topic + " · portret"))
                    fingerprints.add(sha256(resolve(path, asset["file"]).read_bytes()).hexdigest())
                self.assertEqual(len(fingerprints), 2)

    def test_quiet_lines_project_copy_does_not_edit_template(self):
        template = profile_path() / "profile.json"
        before = template.read_bytes()
        with TemporaryDirectory() as temp:
            a = Path(temp) / "a"
            b = Path(temp) / "b"
            profile, folder = project_profile(a, PROFILE_ID, snapshot=True)
            original_weight = profile["weight"]
            profile["weight"] = 0.25
            profile["references"][0]["approved"] = False
            save_profile(profile, folder)
            saved_a, folder_a = project_profile(a, PROFILE_ID)
            saved_b, folder_b = project_profile(b, PROFILE_ID, snapshot=True)
            self.assertEqual(saved_a["weight"], 0.25)
            self.assertEqual(saved_b["weight"], original_weight)
            self.assertFalse(saved_a["references"][0]["approved"])
            self.assertTrue(saved_b["references"][0]["approved"])
            self.assertTrue(all(file.is_relative_to(a.resolve()) for _, file in verified_references(saved_a, folder_a)))
            self.assertTrue(all(file.is_relative_to(b.resolve()) for _, file in verified_references(saved_b, folder_b)))
        self.assertEqual(template.read_bytes(), before)

    def test_background_checkpoints_use_their_own_sampling_settings(self):
        for checkpoint, steps, sampler in (
            ("sdxl_lightning_4step.safetensors", 4, "euler"),
            ("sd_xl_base_1.0.safetensors", 24, "dpmpp_2m"),
        ):
            graph = workflow("test", "", 7, checkpoint)
            self.assertEqual(graph["4"]["inputs"]["ckpt_name"], checkpoint)
            self.assertEqual(graph["3"]["inputs"]["steps"], steps)
            self.assertEqual(graph["3"]["inputs"]["sampler_name"], sampler)
