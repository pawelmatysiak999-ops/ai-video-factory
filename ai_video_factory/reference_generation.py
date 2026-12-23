"""Reference-conditioned SDXL generation; legacy Lightning path is unchanged."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import secrets
import uuid

from PIL import Image, ImageDraw

from .art_direction import (CHARACTER, PROFILE_ID, SCENES, STYLE_PROMPT, NEGATIVE_PROMPT, compose_art_shot,
    draw_actor, file_hash, flat_palette, layout_guide, load_profile, project_profile, verified_references)
from .assets import add_asset, font
from .comfy import ComfyClient
from .planner import plan
from .store import ROOT, asset_by_id, atomic_json, create_project, now, relative, resolve, save_project


def reference_workflow(prompt, negative, seed, references, guide, profile, width=1280, height=720):
    if not references: raise ValueError("Workflow wymaga zatwierdzonych obrazów referencyjnych.")
    graph = {
        "4":{"class_type":"CheckpointLoaderSimple","inputs":{"ckpt_name":profile["checkpoint"]}},
        "6":{"class_type":"CLIPTextEncode","inputs":{"text":prompt,"clip":["4",1]}},
        "7":{"class_type":"CLIPTextEncode","inputs":{"text":negative,"clip":["4",1]}},
        "10":{"class_type":"CLIPVisionLoader","inputs":{"clip_name":"CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"}},
        "11":{"class_type":"IPAdapterModelLoader","inputs":{"ipadapter_file":"ip-adapter-plus_sdxl_vit-h.safetensors"}},
        "15":{"class_type":"LoadImage","inputs":{"image":guide}},
        "16":{"class_type":"VAEEncode","inputs":{"pixels":["15",0],"vae":["4",2]}},
        "3":{"class_type":"KSampler","inputs":{"model":["13",0],"positive":["6",0],"negative":["7",0],
             "latent_image":["16",0],"seed":int(seed),"steps":profile["steps"],"cfg":profile["cfg"],
             "sampler_name":"dpmpp_2m","scheduler":"karras","denoise":profile["denoise"]}},
        "8":{"class_type":"VAEDecode","inputs":{"samples":["3",0],"vae":["4",2]}},
        "9":{"class_type":"SaveImage","inputs":{"images":["8",0],"filename_prefix":"AVF_QuietLines"}},
    }
    last = None
    for i, image in enumerate(references):
        ident = str(30+i)
        graph[ident] = {"class_type":"LoadImage","inputs":{"image":image}}
        if last is None: last = [ident,0]
        else:
            batch = str(60+i)
            graph[batch] = {"class_type":"ImageBatch","inputs":{"image1":last,"image2":[ident,0]}}
            last = [batch,0]
    graph["13"] = {"class_type":"IPAdapterAdvanced","inputs":{"model":["4",0],"ipadapter":["11",0],
          "image":last,"clip_vision":["10",0],"weight":profile["weight"],"weight_type":profile["weight_type"],
          "combine_embeds":"average","start_at":0.0,"end_at":0.85,"embeds_scaling":"V only"}}
    return graph


def create_style_test(base=None):
    profile = load_profile()
    verified_references(profile)
    path, p = create_project("Quiet Lines — 4 kadry do oceny",24,demo=True,**({"base":base} if base is not None else {}))
    project_profile(path, PROFILE_ID, snapshot=True)
    p.update(art_profile_id=PROFILE_ID,production_approved=False,style_test_only=True,
             script="\n".join(s["narration"] for s in SCENES),script_source="original four-scene art-direction test")
    p["shots"] = plan(p["script"],24,count=4)
    geometry_hash = hashlib.sha256(json.dumps(CHARACTER,sort_keys=True).encode()).hexdigest()
    for shot, scene in zip(p["shots"],SCENES):
        shot.update(narration=scene["narration"],visual_note=scene["title"],duration=6.0,
                    pose=scene["pose"],scene=scene["scene"],actor_x=scene["actor_x"],actor_scale=scene["actor_scale"],
                    art_profile_id=PROFILE_ID,prompt=STYLE_PROMPT+", "+scene["prompt"],negative_prompt=NEGATIVE_PROMPT,
                    is_test=True,seed=secrets.randbelow(2**32))
        actor = add_asset(path,p,draw_actor(scene["pose"]),f"Mara · {scene['title']} · wariant testowy", "character", "original-authored-pose-rig",is_test=True,approved=True,
                          metadata={"character_id":CHARACTER["id"],"geometry_sha256":geometry_hash,"pose":scene["pose"],
                                    "approval_scope":"technical consistency only; channel design awaits user review", "interacting_props_included":True})
        shot["character_asset_id"] = actor["id"]
        guide = path/"images"/(shot["id"]+"_layout.png")
        layout_guide(scene["scene"]).save(guide)
        shot["layout_guide"] = relative(path,guide)
    save_project(path,p)
    return path,p


def preflight(client, profile):
    client.check(profile["checkpoint"])
    info = client.call("/object_info/IPAdapterAdvanced")
    if "IPAdapterAdvanced" not in info:
        raise RuntimeError("ComfyUI nie ma węzła IPAdapterAdvanced. Zainstaluj rozszerzenie i uruchom serwer ponownie.")
    for kind, field, filename in (("CLIPVisionLoader","clip_name","CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"),
                                   ("IPAdapterModelLoader","ipadapter_file","ip-adapter-plus_sdxl_vit-h.safetensors")):
        info = client.call("/object_info/"+kind)
        files = info[kind]["input"]["required"][field][0]
        if filename not in files: raise RuntimeError(f"Brak modelu {filename} w ComfyUI.")


def change_pose(path,p,shot,pose):
    if pose not in {s["pose"] for s in SCENES}: raise ValueError("Nieznana poza postaci.")
    profile, _ = project_profile(path, shot["art_profile_id"])
    geometry_hash=hashlib.sha256(json.dumps(profile["character"],sort_keys=True).encode()).hexdigest()
    actor=add_asset(path,p,draw_actor(pose),f"Mara · {pose} · poza", "character","original-authored-pose-rig",is_test=True,approved=True,
                    metadata={"character_id":CHARACTER["id"],"geometry_sha256":geometry_hash,"pose":pose,"interacting_props_included":True})
    shot.update(pose=pose,character_asset_id=actor["id"],status="needs_composition")
    save_project(path,p)
    return actor


def generate_reference_selected(path,p,ids,settings,progress=None):
    if not p.get("art_profile_id"): raise ValueError("Projekt nie ma wybranego profilu referencyjnego.")
    profile, folder = project_profile(path, p["art_profile_id"])
    refs = verified_references(profile, folder)
    selected = [s for s in p["shots"] if s["id"] in ids]
    if p.get("style_test_only") and not p.get("production_approved") and len(p["shots"])>4:
        raise ValueError("Przed zatwierdzeniem stylu dozwolone są wyłącznie cztery ujęcia testowe.")
    if not selected: return []
    client = ComfyClient(settings["comfy_url"],timeout=max(600,settings.get("comfy_timeout",600)))
    preflight(client,profile)
    uploaded = [client.upload_image(file) for ref,file in refs]
    errors = []
    for i,shot in enumerate(selected):
        guide = client.upload_image(resolve(path,shot["layout_guide"]))
        graph = reference_workflow(shot["prompt"],shot["negative_prompt"],shot["seed"],uploaded,guide,profile)
        workflow_file = path/"workflows"/(shot["id"]+"_ipadapter_"+uuid.uuid4().hex[:8]+".json")
        atomic_json(workflow_file,graph)
        source = path/"images"/(shot["id"]+"_sdxl_raw_"+uuid.uuid4().hex[:8]+".png")
        previous = shot.get("comfy_job") or {}
        resume = previous.get("prompt_id") if previous.get("graph")==graph else None
        shot.update(status="generating",error="")
        save_project(path,p)
        def submitted(ident):
            shot["comfy_job"]={"prompt_id":ident,"graph":graph}
            save_project(path,p)
        try:
            ident = client.generate(graph,source,on_submitted=submitted,resume_id=resume)
            with Image.open(source) as image:
                processed = flat_palette(image)
            meta = {"profile":profile["id"],"prompt":shot["prompt"],"seed":shot["seed"],"workflow":relative(path,workflow_file),
                    "reference_inputs":[{"id":ref["id"],"sha256":ref["sha256"],"uploaded_image":name} for (ref,file),name in zip(refs,uploaded)],
                    "conditioning":"IPAdapterAdvanced/style transfer/average + original layout VAE latent",
                    "style_weight":profile["weight"],"denoise":profile["denoise"],"prompt_id":ident,
                    "raw_image":relative(path,source),"raw_sha256":file_hash(source),"palette_remap":profile["palette"],
                    "review_status":"user-review-pending"}
            asset = add_asset(path,p,processed,f"Quiet Lines tło {shot['id']} — do oceny","background", "comfyui-sdxl-ipadapter-style",is_test=True,approved=True,metadata=meta)
            shot.update(background=relative(path,source),background_asset_id=asset["id"],comfy_job=None,status="needs_composition")
            compose_art_shot(path,p,shot)
        except Exception as exc:
            shot.update(status="error",error=str(exc)); errors.append(f"{shot['id']}: {exc}")
        save_project(path,p)
        if progress: progress((i+1)/len(selected),shot["id"])
    return errors


def contact_sheet(path,p):
    shots = [s for s in p["shots"] if s.get("image")]
    sheet = Image.new("RGB",(1600,1000),"#FAF9F6")
    d = ImageDraw.Draw(sheet)
    for i,s in enumerate(shots[:4]):
        with Image.open(resolve(path,s["image"])) as image:
            thumb = image.convert("RGB").resize((768,432),Image.Resampling.LANCZOS)
        x,y=16+(i%2)*800,38+(i//2)*500
        sheet.paste(thumb,(x,y))
        d.text((x,y-29),f"{s['id']} · {s['visual_note']}",font=font(20),fill="#17191B")
        d.text((x,y+442),"QUIET LINES · WARIANT DO OCENY",font=font(15),fill="#547974")
    target = path/"quiet-lines-4-ujecia.png"
    sheet.save(target)
    return target
