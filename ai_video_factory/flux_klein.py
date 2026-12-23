"""Complete frames using the tested Klein distilled multi-reference graph."""
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from PIL import Image

from .art_direction import file_hash
from .comfy import ComfyClient
from .store import asset_by_id, atomic_json, relative, resolve, save_project


FLUX_CHECKPOINT = "flux-2-klein-4b-fp8.safetensors"
FLUX_URL = "http://127.0.0.1:8191"
TEXT_ENCODER = "Qwen3-4B-Q8_0.gguf"
VAE = "flux2-vae.safetensors"
MAX_CHARACTER_REFS = 2
MAX_PROP_REFS = 2
WIDTH, HEIGHT = 1280, 720
REFERENCE_BUDGET_MP = 0.26
REFERENCE_WEIGHTS = {"character": 1.25, "prop": 1.0, "location": 0.7}
FLUX_ACTIONS = {
    "observe": ("Ogląda bez dotykania", "Show the protagonist looking at the object, with a clear gap between both hands and the object."),
    "repair": ("Naprawia", "Show the protagonist's hand on the tool handle and the tool's working end seated against the named fastener. The hand, the tool and the fastener form one visible chain of contact in the same shot."),
    "carry": ("Niesie", "Show the protagonist mid-stride. The fingers wrap around the object's handle, and the object hangs immediately below that grip."),
    "set_down": ("Odkłada", "Show the moment the object's base meets the specified surface. One hand still grips the handle or supports the object as it is set down. The object visibly rests on the surface."),
    "check": ("Sprawdza", "The protagonist looks at the specified indicator or inspection point. Show its reading surface unobstructed and the device physically mounted to the installation."),
    "touch": ("Dotyka", "Show the specified hand making direct, visible contact with the named part. Keep the other hand relaxed."),
    "stand": ("Stoi obok", "The protagonist stands on both feet beside the object. Show a visible gap between the person's hands and the object."),
    "use_tool": ("Używa narzędzia", "The hand grasps the tool's handle, and its working end contacts the specified target. Show the grip and the contact point clearly."),
}


def scene_description(shot):
    return (shot.get("scene_prompt") or shot.get("visual_note") or shot["narration"]).strip()


def flux_workflow(prompt, seed, images, megapixels=None):
    if not images:
        raise ValueError("FLUX wymaga wybranej referencji postaci.")
    graph = {
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": FLUX_CHECKPOINT, "weight_dtype": "default"}},
        "10": {"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": TEXT_ENCODER, "type": "flux2"}},
        "11": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["10", 0]}},
        "7": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["6", 0]}},
        "5": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": WIDTH, "height": HEIGHT, "batch_size": 1}},
        "24": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "25": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "26": {"class_type": "Flux2Scheduler", "inputs": {"steps": 4, "width": WIDTH, "height": HEIGHT}},
        "3": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["24", 0], "guider": ["27", 0], "sampler": ["25", 0],
            "sigmas": ["26", 0], "latent_image": ["5", 0],
        }},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["11", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "AVF_FLUX"}},
    }
    positive, negative = ["6", 0], ["7", 0]
    sizes = megapixels if megapixels is not None else [min(0.13, REFERENCE_BUDGET_MP / len(images))] * len(images)
    for index, (name, size) in enumerate(zip(images, sizes, strict=True)):
        load, scale, encode, pos, neg = map(str, range(30 + 5 * index, 35 + 5 * index))
        graph[load] = {"class_type": "LoadImage", "inputs": {"image": name}}
        graph[scale] = {"class_type": "ImageScaleToTotalPixels", "inputs": {
            "image": [load, 0], "upscale_method": "area", "megapixels": size, "resolution_steps": 16,
        }}
        graph[encode] = {"class_type": "VAEEncode", "inputs": {"pixels": [scale, 0], "vae": ["11", 0]}}
        graph[pos] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": positive, "latent": [encode, 0]}}
        graph[neg] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": negative, "latent": [encode, 0]}}
        positive, negative = [pos, 0], [neg, 0]
    graph["27"] = {"class_type": "CFGGuider", "inputs": {
        "model": ["4", 0], "positive": positive, "negative": negative, "cfg": 1.0,
    }}
    return graph


def approved_references(path, project, ids, kinds):
    refs = []
    for ident in dict.fromkeys(ids):
        asset = asset_by_id(project, ident)
        if not asset or not asset["approved"] or asset["kind"] not in kinds:
            raise ValueError("Referencja jest niedostępna lub niezatwierdzona w tym projekcie. Zaktualizuj wybór.")
        file = resolve(path, asset["file"])
        if not file.is_file():
            raise ValueError(f"Brak pliku referencji „{asset['name']}”.")
        refs.append((asset, file))
    return refs


def shot_prompt(scene, style, shot, refs):
    action = shot.get("flux_action", "")
    detail = shot.get("flux_action_detail", "").strip()
    if action and action not in FLUX_ACTIONS:
        raise ValueError("Wybierz znaną akcję FLUX.")
    action_text = " ".join(part for part in (detail, FLUX_ACTIONS[action][1] if action else "") if part)
    roles = {
        "character": "Appearance guide for the one protagonist. Match face, proportions, outfit and shoes. Redraw the protagonist in the action pose.",
        "prop": "Design guide for the object in the scene. Match shape, colors and parts, at the scale and position described in the shot.",
        "location": "Architecture and material guide for the one setting. Redraw it from the shot's viewpoint.",
    }
    guide = [
        f"Image {ref['image_number']} ({ref['name']}). {roles[ref['role']]} {ref['visual_traits']}".strip()
        for ref in refs
    ]
    sections = [
        "Draw a single, full-bleed 16:9 animated film still of one moment. Exactly one protagonist appears once. "
        "The protagonist and the named objects share one continuous setting, viewpoint and perspective."
    ]
    if action_text:
        sections.append(f"Main action: {action_text}")
    sections.extend([f"Scene: {scene}", *guide, f"Visual style: {style}",
                     "The references are design guides for this scene. No repeated protagonist, inset, panel divider, "
                     "split screen, storyboard layout, text, logos, or watermarks."])
    return "\n".join(sections)


def preflight(client):
    try:
        client.call("/system_stats", timeout=4)
    except RuntimeError as exc:
        raise RuntimeError("Uruchom lokalny FLUX plikiem lokalny serwer ComfyUI dla FLUX i poczekaj na gotowość.") from exc
    for node, field, filename in (
        ("UNETLoader", "unet_name", FLUX_CHECKPOINT),
        ("CLIPLoaderGGUF", "clip_name", TEXT_ENCODER),
        ("VAELoader", "vae_name", VAE),
    ):
        info = client.call("/object_info/" + node)
        if node not in info or filename not in info[node]["input"]["required"][field][0]:
            raise RuntimeError(f"Brak {node} lub {filename} w lokalnym FLUX. Sprawdź lokalny serwer ComfyUI dla FLUX.")
    if "ReferenceLatent" not in client.call("/object_info/ReferenceLatent"):
        raise RuntimeError("Lokalny ComfyUI nie obsługuje węzła ReferenceLatent.")


def generate_flux_selected(path, project, ids, settings, progress=None):
    shots = [shot for shot in project["shots"] if shot["id"] in ids]
    if not shots:
        return []
    character_ids = settings.get("character_reference_ids", [])
    if not 1 <= len(character_ids) <= MAX_CHARACTER_REFS:
        raise ValueError("W Ustawieniach projektu wybierz jedną lub dwie zatwierdzone referencje postaci.")
    characters = approved_references(path, project, character_ids, {"character_reference"})
    style = settings["visual_style"].strip()
    if not style:
        raise ValueError("W Ustawieniach projektu wpisz opis stylu dla pełnych kadrów FLUX.")
    client = ComfyClient(settings.get("flux_url", FLUX_URL), timeout=settings["comfy_timeout"])
    preflight(client)

    uploaded = {}
    errors = []
    for index, shot in enumerate(shots):
        try:
            scene = scene_description(shot)
            if not scene:
                raise ValueError("Wpisz opis pełnego kadru.")
            prop_ids = shot.get("prop_reference_ids", [])
            if len(prop_ids) > MAX_PROP_REFS:
                raise ValueError("Wybierz najwyżej dwie referencje rekwizytów na kadr.")
            props = approved_references(path, project, prop_ids, {"prop", "prop_reference"})
            place_id = shot.get("location_reference_id")
            places = approved_references(path, project, [place_id] if place_id else [], {"location_reference"})
            sources = [(role, asset, file) for role, items in (
                ("character", characters), ("prop", props), ("location", places)
            ) for asset, file in items]
            total_weight = sum(REFERENCE_WEIGHTS[role] for role, _, _ in sources)
            refs = []
            for number, (role, asset, file) in enumerate(sources, 1):
                if asset["id"] not in uploaded:
                    digest = file_hash(file)
                    name = client.upload_image(file)
                    if Path(name).stem != "avf_" + digest[:20]:
                        raise ValueError("Plik referencji zmienił się podczas przesyłania.")
                    uploaded[asset["id"]] = (name, digest)
                name, digest = uploaded[asset["id"]]
                refs.append({
                    "image_number": number, "asset_id": asset["id"], "role": role, "name": asset["name"],
                    "file": asset["file"], "uploaded_image": name, "sha256": digest,
                    "visual_traits": asset.get("metadata", {}).get("visual_traits", ""),
                    "megapixels": min(0.13, REFERENCE_BUDGET_MP * REFERENCE_WEIGHTS[role] / total_weight),
                })
            prompt = shot_prompt(scene, style, shot, refs)
            graph = flux_workflow(prompt, shot["seed"], [ref["uploaded_image"] for ref in refs],
                                  [ref["megapixels"] for ref in refs])
            token = uuid4().hex[:8]
            workflow_file = path / "workflows" / f"{shot['id']}_flux_{token}.json"
            target = path / "images" / f"{shot['id']}_flux_{token}.png"
            atomic_json(workflow_file, graph)
            old = shot.get("comfy_job") or {}
            resume = old.get("prompt_id") if old.get("graph") == graph and old.get("server") == client.url else None
            shot.update(status="generating", error="")
            save_project(path, project)

            def submitted(prompt_id):
                shot["comfy_job"] = {"prompt_id": prompt_id, "server": client.url, "graph": graph}
                save_project(path, project)

            started = perf_counter()
            prompt_id = client.generate(graph, target, on_submitted=submitted, resume_id=resume)
            with Image.open(target) as frame:
                if frame.size != (WIDTH, HEIGHT):
                    raise ValueError("FLUX zwrócił kadr o nieprawidłowych wymiarach.")
            is_test = bool(project.get("demo") or shot.get("is_test"))
            image_path = relative(path, target)
            if shot.get("image"):
                shot["history"].append(shot.get("image_metadata") or {
                    "image": shot["image"], "seed": shot["seed"], "prompt": shot["prompt"], "is_test": shot["is_test"],
                })
            metadata = {
                "image": image_path, "project_id": project["id"], "prompt": prompt, "scene_prompt": scene,
                "visual_style": style, "flux_action": shot.get("flux_action", ""),
                "flux_action_detail": shot.get("flux_action_detail", ""),
                "seed": shot["seed"], "is_test": is_test, "checkpoint": FLUX_CHECKPOINT,
                "workflow": relative(path, workflow_file), "prompt_id": prompt_id, "references": refs,
                "seconds": round(perf_counter() - started, 2), "sha256": file_hash(target),
            }
            shot.update(image=image_path, image_metadata=metadata, is_test=is_test,
                        status="ready", error="", comfy_job=None)
        except Exception as exc:
            shot.update(status="error", error=str(exc))
            errors.append(f"{shot['id']}: {exc}")
        save_project(path, project)
        if progress:
            progress((index + 1) / len(shots), shot["id"])
    return errors
