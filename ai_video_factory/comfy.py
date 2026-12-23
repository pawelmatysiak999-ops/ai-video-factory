from __future__ import annotations

import json
import hashlib
import time
import uuid
from urllib import error, parse, request

from PIL import Image
from .store import local_url, open_local


BACKGROUND_CHECKPOINTS = {
    "sdxl_lightning_4step.safetensors": (4, 1.0, "euler", "sgm_uniform"),
    "sd_xl_base_1.0.safetensors": (24, 5.0, "dpmpp_2m", "karras"),
}


def workflow(prompt, negative, seed, checkpoint, width=1280, height=720):
    if width % 8 or height % 8 or width * height > 1600 * 1024:
        raise ValueError("Wymiary muszą być podzielne przez 8 i mieścić się w limicie pamięci.")
    steps, cfg, sampler, scheduler = BACKGROUND_CHECKPOINTS[checkpoint]
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "3": {"class_type": "KSampler", "inputs": {"model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
                "latent_image": ["5", 0], "seed": int(seed), "steps": steps, "cfg": cfg,
                "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "AI_Video_Factory"}},
    }


class ComfyClient:
    def __init__(self, url="http://127.0.0.1:8188", timeout=300, poll_interval=0.75):
        self.url = local_url(url)
        self.timeout, self.poll_interval = timeout, poll_interval

    def call(self, endpoint, data=None, timeout=15):
        req = request.Request(self.url + endpoint, data=json.dumps(data).encode() if data is not None else None,
                              headers={"Content-Type": "application/json"})
        try:
            with open_local(req, timeout=timeout) as response:
                return json.load(response)
        except error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:1800]
            raise RuntimeError(f"ComfyUI HTTP {exc.code}: {body}") from exc
        except (error.URLError, TimeoutError) as exc:
            raise RuntimeError("Brak połączenia z lokalnym ComfyUI. Uruchom lokalny serwer ComfyUI.") from exc

    def check(self, checkpoint):
        info = self.call("/object_info/CheckpointLoaderSimple")
        available = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        if checkpoint not in available:
            raise RuntimeError(f"Nie znaleziono modelu {checkpoint}. Dostępne: {', '.join(available) or 'brak'}")
        return available

    def upload_image(self, path):
        """Upload to the already validated localhost server, never to a cloud API."""
        data = path.read_bytes()
        if len(data) > 30*1024*1024:
            raise ValueError("Referencja przekracza 30 MB.")
        name = "avf_" + hashlib.sha256(data).hexdigest()[:20] + ".png"
        boundary = "AVF" + uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n').encode() + data
        for key, value in (("type","input"),("overwrite","true")):
            body += f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}'.encode()
        body += f"\r\n--{boundary}--\r\n".encode()
        req = request.Request(self.url+"/upload/image",data=body,headers={"Content-Type":f"multipart/form-data; boundary={boundary}"})
        with open_local(req,timeout=45) as response:
            result = json.load(response)
        name = result.get("name", "")
        if not name: raise RuntimeError("ComfyUI nie zwróciło nazwy przesłanej referencji.")
        return (result.get("subfolder", "").strip("/")+"/"+name).lstrip("/")

    def generate(self, graph, target, on_submitted=None, resume_id=None):
        ident = resume_id
        if not ident:
            result = self.call("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})
            if result.get("node_errors") or not result.get("prompt_id"):
                raise RuntimeError("ComfyUI odrzuciło workflow: " + json.dumps(result, ensure_ascii=False)[:1800])
            ident = result["prompt_id"]
            if on_submitted:
                on_submitted(ident)
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            history = self.call("/history/" + parse.quote(ident, safe=""))
            item = history.get(ident)
            if item:
                status = item.get("status", {})
                if status.get("status_str") == "error":
                    raise RuntimeError("Błąd generowania ComfyUI: " + json.dumps(status.get("messages", []), ensure_ascii=False)[:1800])
                images = item.get("outputs", {}).get("9", {}).get("images", [])
                if images:
                    query = parse.urlencode({k: images[0].get(k, "") for k in ("filename", "subfolder", "type")})
                    with open_local(self.url + "/view?" + query, timeout=45) as response:
                        target.write_bytes(response.read())
                    with Image.open(target) as image:
                        image.verify()
                    return ident
                if status.get("completed"):
                    raise RuntimeError("ComfyUI zakończyło zadanie bez obrazu w węźle SaveImage 9.")
            time.sleep(self.poll_interval)
        raise TimeoutError(f"Przekroczono czas oczekiwania; zadanie {ident} może nadal działać. Wznów je przyciskiem generowania z tym samym seedem.")
