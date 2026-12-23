from __future__ import annotations

from pathlib import Path
import uuid

from .assets import add_asset, compose, create_test_library
from .comfy import BACKGROUND_CHECKPOINTS, ComfyClient, workflow
from .flux_klein import FLUX_CHECKPOINT, generate_flux_selected
from .planner import DEMO_LINES, plan
from .store import atomic_json, create_project, project_settings, relative, save_project


def create_demo(base=None):
    args = {"base": base} if base is not None else {}
    path, p = create_project("Nori and the Rooftop Seed — DEMO", 60, demo=True, **args)
    p.update(script="\n".join(DEMO_LINES), script_source="original-handwritten-demo")
    p["shots"] = plan(p["script"], 60, demo=True)
    save_project(path, p)
    return path, p


def compose_selected(path, project, ids, progress=None):
    selected = [s for s in project["shots"] if s["id"] in ids]
    errors = []
    for i, shot in enumerate(selected):
        try:
            if shot.get("art_profile_id"):
                from .art_direction import compose_art_shot
                compose_art_shot(path,project,shot)
            else:
                compose(path, project, shot)
        except Exception as exc:
            shot.update(status="error", error=str(exc))
            errors.append(f"{shot['id']}: {exc}")
        save_project(path, project)
        if progress:
            progress((i+1)/len(selected), shot["id"])
    return errors


def generate_selected(path, project, ids, settings, progress=None):
    if project.get("art_profile_id"):
        from .reference_generation import generate_reference_selected
        return generate_reference_selected(path,project,ids,settings,progress)
    effective = project_settings(project, settings)
    checkpoint = effective["checkpoint"]
    if checkpoint == FLUX_CHECKPOINT:
        return generate_flux_selected(path, project, ids, settings | effective, progress)
    client = ComfyClient(settings["comfy_url"], timeout=settings["comfy_timeout"])
    if checkpoint not in BACKGROUND_CHECKPOINTS:
        raise ValueError("Wybierz pełny checkpoint SDXL-Lightning 4-step albo SDXL Base w ustawieniach projektu.")
    client.check(checkpoint)
    source = "comfyui-sdxl-base" if checkpoint == "sd_xl_base_1.0.safetensors" else "comfyui-sdxl-lightning-4step"
    selected = [s for s in project["shots"] if s["id"] in ids]
    errors = []
    for i, shot in enumerate(selected):
        graph = workflow(shot["prompt"], shot["negative_prompt"], shot["seed"], checkpoint, settings["width"], settings["height"])
        graph_file = path / "workflows" / (shot["id"] + "_" + uuid.uuid4().hex[:8] + ".json")
        atomic_json(graph_file, graph)
        # A timeout retains the prompt ID; a changed workflow queues a new job.
        old = shot.get("comfy_job") or {}
        resume = old.get("prompt_id") if old.get("graph") == graph else None
        shot.update(status="generating", error="")
        save_project(path, project)
        target = path / "images" / (shot["id"] + "_bg_" + uuid.uuid4().hex[:8] + ".png")
        def submitted(prompt_id):
            shot["comfy_job"] = {"prompt_id": prompt_id, "graph": graph}
            save_project(path, project)
        try:
            client.generate(graph, target, on_submitted=submitted, resume_id=resume)
            from PIL import Image
            with Image.open(target) as image:
                bg = add_asset(path, project, image, f"Tło {shot['id']} — do zatwierdzenia", "background", source, metadata={"prompt": shot["prompt"], "seed": shot["seed"], "workflow": relative(path, graph_file)})
            shot.update(background=relative(path, target), background_asset_id=bg["id"], status="awaiting_approval", comfy_job=None)
        except Exception as exc:
            shot.update(status="error", error=str(exc))
            errors.append(f"{shot['id']}: {exc}")
        save_project(path, project)
        if progress:
            progress((i+1)/len(selected), shot["id"])
    return errors
