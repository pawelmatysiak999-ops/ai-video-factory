import copy
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from PIL import Image

from ai_video_factory.assets import add_asset, compose, create_test_library
from ai_video_factory.comfy import ComfyClient, workflow
from ai_video_factory.media import export_video, import_narration, script_hash, wav_duration
from ai_video_factory.planner import DEMO_LINES, plan
from ai_video_factory.service import compose_selected, create_demo, generate_selected
from ai_video_factory.store import DEFAULT_CONFIG, ROOT, asset_by_id, invalidate_audio, load_project, local_url, project_lock, resolve, save_project


class FactoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.path, self.p = create_demo(base=self.base)

    def tearDown(self):
        self.temp.cleanup()

    def test_full_length_plan_keeps_every_word(self):
        text = " ".join(f"This is original scene number {i}, with something to discover." for i in range(145))
        for seconds in (600, 630, 660):
            shots = plan(text, seconds)
            self.assertTrue(105 <= len(shots) <= 120)
            self.assertEqual(" ".join(s["narration"] for s in shots), text)
            self.assertAlmostEqual(sum(s["duration"] for s in shots), seconds)
            self.assertTrue(all(s["duration"] > 0 for s in shots))

    def test_short_text_and_empty_validation(self):
        self.assertEqual(len(plan("One word.", 60, 120)), 2)
        for text in ("", "  ", "!!! ..."):
            with self.assertRaises(ValueError): plan(text, 60)

    def test_library_approval_and_transparency(self):
        with self.assertRaises(ValueError):
            add_asset(self.path, self.p, Image.new("RGB", (100,100)), "bad", "character", "test")
        create_test_library(self.path, self.p)
        char = asset_by_id(self.p, self.p["shots"][0]["character_asset_id"])
        char["approved"] = False
        with self.assertRaisesRegex(ValueError, "zatwierdź"):
            compose(self.path, self.p, self.p["shots"][0])

    def test_selective_regeneration_preserves_other_shots_and_history(self):
        create_test_library(self.path, self.p)
        compose_selected(self.path, self.p, ["S001", "S002"])
        before = copy.deepcopy(self.p["shots"][1:])
        old_image = self.p["shots"][0]["image"]
        old_seed = self.p["shots"][0]["seed"]
        self.p["shots"][0]["seed"] += 1
        self.assertFalse(compose_selected(self.path, self.p, ["S001"]))
        self.assertEqual(before, self.p["shots"][1:])
        s = self.p["shots"][0]
        self.assertNotEqual(old_image, s["image"])
        self.assertTrue(resolve(self.path, old_image).exists())
        self.assertEqual(s["history"][0]["seed"], old_seed)
        self.assertTrue(s["is_test"])
        with Image.open(resolve(self.path, s["image"])) as im:
            self.assertEqual(im.size, (1920,1080))
            self.assertEqual(im.getpixel((5,5)), (178,63,53))
        loaded = load_project(self.path)
        self.assertEqual(loaded["shots"][0]["image"], s["image"])

    def test_missing_asset_fails_cleanly(self):
        self.assertEqual(len(compose_selected(self.path, self.p, ["S001"])), 1)
        self.assertEqual(self.p["shots"][0]["status"], "error")

    def test_export_preflight(self):
        with self.assertRaises(ValueError): export_video(self.path, self.p)
        self.p["audio"] = {"script_hash":"outdated"}
        with self.assertRaisesRegex(ValueError, "Scenariusz"):
            export_video(self.path, self.p)

    def test_import_boundaries(self):
        import wave
        source = self.base / "voice.wav"
        with wave.open(str(source), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"\0\0"*24000*60)
        target = import_narration(self.path, self.p, source, [i*5.0 for i in range(13)])
        self.assertEqual(wav_duration(target), 60)
        self.assertTrue(all(s["duration"] == 5 for s in self.p["shots"]))
        self.assertEqual(self.p["audio"]["sync"], "manual-boundaries")
        with self.assertRaises(ValueError): import_narration(self.path, self.p, source, [0,60])
        with self.assertRaises(ValueError): import_narration(self.path, self.p, source, [float("nan")]+list(range(1,13)))
        import_narration(self.path, self.p, source)
        self.assertEqual(self.p["audio"]["sync"], "estimated-by-word-count")
        invalidate_audio(self.p)
        self.assertIsNone(self.p["audio"])

    def test_path_localhost_and_lock(self):
        with self.assertRaises(ValueError): resolve(self.path, "../../outside.txt")
        for url in ("https://example.com", "http://127.0.0.1.evil.com:8188", "http://user@localhost:8188"):
            with self.assertRaises(ValueError): local_url(url)
        self.assertEqual(local_url("http://localhost:8188/"), "http://localhost:8188")
        with project_lock(self.path):
            with self.assertRaises(RuntimeError):
                with project_lock(self.path): pass
        with project_lock(self.path): pass


class ComfyContractTests(unittest.TestCase):
    """Real local HTTP requests against a fake server; NOT an inference test."""
    @classmethod
    def setUpClass(cls):
        cls.received, cls.mode, cls.count = None, "ok", 0
        buf = io.BytesIO()
        Image.new("RGB", (128,72), "#73A5A5").save(buf, format="PNG")
        cls.png = buf.getvalue()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def output(self, value):
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(json.dumps(value).encode())
            def do_POST(self):
                cls.received = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                cls.count += 1
                self.output({"prompt_id":"fake-local-job", "node_errors":{}})
            def do_GET(self):
                if self.path.startswith("/object_info"):
                    self.output({"CheckpointLoaderSimple":{"input":{"required":{"ckpt_name":[["sdxl_lightning_4step.safetensors"]]}}}})
                elif self.path.startswith("/history"):
                    if cls.mode == "error": self.output({"fake-local-job":{"status":{"status_str":"error", "messages":["CUDA out of memory"]}}})
                    elif cls.mode == "timeout": self.output({})
                    else: self.output({"fake-local-job":{"status":{"completed":True},"outputs":{"9":{"images":[{"filename":"a b.png", "type":"output", "subfolder":""}]}}}})
                else:
                    self.send_response(200); self.end_headers(); self.wfile.write(cls.png)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()

    def setUp(self):
        type(self).mode = "ok"
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self): self.temp.cleanup()

    def test_lightning_workflow_and_http(self):
        graph = workflow("empty rooftop", "text", 42, "sdxl_lightning_4step.safetensors")
        sampler = graph["3"]["inputs"]
        self.assertEqual((sampler["steps"],sampler["cfg"],sampler["scheduler"],sampler["sampler_name"]), (4,1.0,"sgm_uniform","euler"))
        self.assertEqual(graph["5"]["inputs"]["batch_size"], 1)
        client = ComfyClient(self.url, timeout=0.5, poll_interval=0.01)
        client.check("sdxl_lightning_4step.safetensors")
        with self.assertRaises(RuntimeError): client.check("missing.safetensors")
        received_ids = []
        client.generate(graph, self.base / "result.png", on_submitted=received_ids.append)
        self.assertEqual(received_ids, ["fake-local-job"])
        self.assertEqual(type(self).received["prompt"], graph)

    def test_generation_error_and_timeout_resume(self):
        client = ComfyClient(self.url, timeout=0.04, poll_interval=0.01)
        type(self).mode = "error"
        with self.assertRaisesRegex(RuntimeError, "CUDA"):
            client.generate({}, self.base / "result.png")
        type(self).mode = "timeout"
        with self.assertRaises(TimeoutError): client.generate({}, self.base / "result.png")
        count = type(self).count
        type(self).mode = "ok"
        client.generate({}, self.base / "result.png", resume_id="fake-local-job")
        self.assertEqual(type(self).count, count)

    def test_selected_comfy_batch_writes_only_selected_shot(self):
        path, p = create_demo(base=self.base)
        before = copy.deepcopy(p["shots"][1:])
        cfg = DEFAULT_CONFIG | {"comfy_url":self.url}
        self.assertFalse(generate_selected(path, p, ["S001"], cfg))
        self.assertEqual(p["shots"][1:], before)
        self.assertEqual(p["shots"][0]["status"], "awaiting_approval")
        self.assertFalse(p["library"][0]["approved"])
        self.assertTrue(list((path / "workflows").glob("*.json")))


if __name__ == "__main__": unittest.main(verbosity=2)
