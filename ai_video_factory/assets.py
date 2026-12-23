from __future__ import annotations

from pathlib import Path
import textwrap
import uuid

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .store import asset_by_id, now, relative, resolve, save_project


def font(size=28):
    for path in ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def add_asset(path, project, image: Image.Image, name, kind, source, is_test=False, approved=False, metadata=None):
    if kind not in {"character", "background", "prop", "character_reference", "prop_reference", "location_reference"}:
        raise ValueError("Nieznany typ elementu.")
    needs_alpha = kind in {"character", "prop"}
    image = ImageOps.exif_transpose(image).convert("RGBA" if needs_alpha else "RGB")
    if needs_alpha:
        lo, hi = image.getchannel("A").getextrema()
        if lo == 255 or hi == 0:
            raise ValueError("Postać/rekwizyt musi być PNG z przezroczystym tłem i widocznym obiektem.")
    ident = uuid.uuid4().hex[:12]
    target = path / "assets" / f"{ident}.png"
    image.save(target)
    asset = {"id": ident, "name": name, "kind": kind, "file": relative(path, target),
             "source": source, "is_test": is_test, "approved": approved, "created_at": now(),
             "metadata": metadata or {}}
    project["library"].append(asset)
    save_project(path, project)
    return asset


def test_robot():
    im = Image.new("RGBA", (540, 720))
    d = ImageDraw.Draw(im)
    edge, teal, light, orange = "#142F3E", "#53BDB6", "#F4E6C7", "#F59854"
    d.ellipse((60, 665, 490, 710), fill=(18, 42, 51, 45))
    d.rounded_rectangle((166, 500, 224, 671), 24, fill=teal, outline=edge, width=8)
    d.rounded_rectangle((315, 500, 373, 671), 24, fill=teal, outline=edge, width=8)
    d.rounded_rectangle((115, 635, 234, 690), 18, fill=edge)
    d.rounded_rectangle((303, 635, 422, 690), 18, fill=edge)
    d.rounded_rectangle((122, 325, 410, 540), 45, fill=teal, outline=edge, width=10)
    d.rounded_rectangle((67, 350, 135, 530), 25, fill=teal, outline=edge, width=9)
    d.rounded_rectangle((400, 350, 468, 530), 25, fill=teal, outline=edge, width=9)
    d.line((270, 98, 270, 40), fill=edge, width=10)
    d.ellipse((251, 18, 290, 57), fill=orange, outline=edge, width=7)
    d.rounded_rectangle((76, 95, 459, 335), 60, fill=teal, outline=edge, width=11)
    d.rounded_rectangle((110, 126, 425, 298), 42, fill=light, outline=edge, width=7)
    for x in (191, 347):
        d.ellipse((x-17, 178, x+17, 215), fill=edge)
        d.ellipse((x-6, 183, x+1, 191), fill="white")
    d.arc((230, 203, 312, 258), 15, 165, fill=edge, width=6)
    d.rounded_rectangle((109, 314, 427, 366), 18, fill=orange, outline=edge, width=7)
    d.polygon([(358, 347), (421, 351), (439, 451), (383, 433)], fill=orange, outline=edge, width=6)
    d.ellipse((226, 406, 307, 487), fill=light, outline=edge, width=6)
    d.line((243, 446, 259, 462, 290, 429), fill=teal, width=9)
    return im


def test_prop():
    im = Image.new("RGBA", (300, 360))
    d = ImageDraw.Draw(im)
    d.polygon([(74, 192), (230, 192), (207, 329), (99, 329)], fill="#DB8D64", outline="#293E40", width=7)
    d.rounded_rectangle((58, 173, 246, 211), 8, fill="#F3AC76", outline="#293E40", width=7)
    d.line((152, 177, 152, 81), fill="#427B55", width=10)
    d.ellipse((75, 63, 151, 115), fill="#63B875", outline="#293E40", width=5)
    d.ellipse((154, 35, 244, 91), fill="#84CF83", outline="#293E40", width=5)
    return im


def test_background(setting):
    im = Image.new("RGB", (1280, 720), "#F4DAB5")
    d = ImageDraw.Draw(im)
    if setting == "workshop":
        d.rectangle((0, 0, 1280, 510), fill="#8AB5B2")
        for x, y, r in [(170, 160, 88), (1050, 155, 115), (810, 190, 62)]:
            d.ellipse((x-r, y-r, x+r, y+r), fill="#F9E9C7", outline="#304D55", width=9)
            d.line((x, y-r+24, x, y, x+35, y+20), fill="#304D55", width=7)
        d.rectangle((0, 520, 1280, 720), fill="#C69169")
        d.rounded_rectangle((65, 430, 1200, 488), 12, fill="#A56D4F", outline="#304D55", width=7)
        d.rectangle((100, 488, 141, 640), fill="#7D5C49")
        d.rectangle((1115, 488, 1156, 640), fill="#7D5C49")
    else:
        d.ellipse((980, 55, 1100, 175), fill="#F7B45C")
        for i, x in enumerate(range(-30, 1300, 140)):
            top = 250 - (i % 3) * 40
            d.rectangle((x, top, x+115, 510), fill=["#86A3A6", "#709497", "#A9B8AA"][i % 3])
            for y in range(top+25, 490, 55):
                d.rectangle((x+23, y, x+46, y+22), fill="#E8D4AC")
        d.rectangle((0, 490, 1280, 720), fill="#D2AB89")
        d.rectangle((0, 460, 1280, 510), fill="#F2C49C", outline="#304D55", width=6)
        if setting == "garden":
            for x in (90, 920, 1050):
                d.rectangle((x, 520, x+125, 630), fill="#AA7550", outline="#304D55", width=5)
                for k in range(3):
                    d.ellipse((x-10+k*36, 440-k%2*38, x+60+k*36, 555), fill=["#659F6A", "#7EB66D", "#38796B"][k], outline="#304D55", width=4)
    return im


def create_test_library(path, project):
    if any(a.get("metadata", {}).get("test_library") for a in project["library"]):
        return
    common = {"source": "temporary-programmatic-art", "is_test": True, "approved": True,
              "metadata": {"test_library": True}}
    add_asset(path, project, test_robot(), "Nori — TEST, autorski robot", "character", **common)
    add_asset(path, project, test_prop(), "Sadzonka — TEST", "prop", **common)
    for setting in ("workshop", "rooftop", "garden"):
        add_asset(path, project, test_background(setting), f"{setting} — TEST", "background",
                  source=common["source"], is_test=True, approved=True, metadata={"test_library": True, "setting": setting})
    character = next(a for a in project["library"] if a["kind"] == "character" and a["is_test"])
    prop = next(a for a in project["library"] if a["kind"] == "prop" and a["is_test"])
    for i, shot in enumerate(project["shots"]):
        bg = next(a for a in project["library"] if a["kind"] == "background" and a["metadata"].get("setting") == shot["setting"])
        shot.update(character_asset_id=character["id"], background_asset_id=bg["id"],
                    prop_asset_ids=[prop["id"]] if i >= 4 else [],
                    character_x=[0.38, 0.52, 0.63][i % 3], character_scale=[0.66, 0.72, 0.62][i % 3])
    save_project(path, project)


def compose(path, project, shot, background_override=None, source_is_test=False):
    bg = asset_by_id(project, shot.get("background_asset_id")) if not background_override else None
    assets = []
    if bg:
        assets.append(bg)
        bg_file = resolve(path, bg["file"])
    elif background_override:
        bg_file = background_override
    elif shot.get("background"):
        bg_file = resolve(path, shot["background"])
    else:
        raise ValueError("Wybierz zatwierdzone tło lub wygeneruj je w ComfyUI.")
    ids = [shot.get("character_asset_id")] + shot.get("prop_asset_ids", [])
    for ident in filter(None, ids):
        asset = asset_by_id(project, ident)
        if not asset:
            raise ValueError("Element biblioteki nie istnieje.")
        assets.append(asset)
    if any(not a["approved"] for a in assets):
        raise ValueError("Najpierw zatwierdź wybrane elementy w bibliotece.")
    if not shot.get("character_asset_id"):
        raise ValueError("Wybierz zatwierdzoną postać PNG. Seed nie zapewnia tożsamości bohatera.")
    with Image.open(bg_file) as source:
        canvas = ImageOps.fit(source.convert("RGB"), (1920, 1080), method=Image.Resampling.LANCZOS).convert("RGBA")
    character = asset_by_id(project, shot["character_asset_id"])
    with Image.open(resolve(path, character["file"])) as source:
        cutout = source.convert("RGBA")
    h = int(1080 * shot.get("character_scale", 0.66))
    cutout.thumbnail((int(1920 * 0.6), h), Image.Resampling.LANCZOS)
    x = round(1920 * shot.get("character_x", 0.5) - cutout.width / 2)
    canvas.alpha_composite(cutout, (x, 1025-cutout.height))
    for j, ident in enumerate(shot.get("prop_asset_ids", [])):
        a = asset_by_id(project, ident)
        with Image.open(resolve(path, a["file"])) as source:
            prop = source.convert("RGBA")
        prop.thumbnail((310, 370), Image.Resampling.LANCZOS)
        canvas.alpha_composite(prop, (int(1340 - 330*j), 1030-prop.height))
    is_test = source_is_test or any(a["is_test"] for a in assets)
    if is_test:
        d = ImageDraw.Draw(canvas)
        d.rectangle((0, 0, 1920, 64), fill="#B23F35")
        d.text((35, 10), "TEST / TEMPORARY ART — AI VIDEO FACTORY", font=font(30), fill="white")
        d.text((35, 1018), f"{shot['id']}  |  Nori and the Rooftop Seed", font=font(25), fill="#173C44", stroke_width=1, stroke_fill="#F3DDBB")
    target = path / "images" / f"{shot['id']}_{uuid.uuid4().hex[:8]}.png"
    canvas.convert("RGB").save(target, optimize=True)
    if shot.get("image"):
        shot["history"].append(shot.get("image_metadata") or {"image": shot["image"], "seed": shot["seed"], "prompt": shot["prompt"], "is_test": shot["is_test"]})
    metadata = {"image": relative(path, target), "seed": shot["seed"], "prompt": shot["prompt"], "is_test": is_test,
                "created_at": now(), "assets": [{k:a[k] for k in ("id", "file", "source", "is_test", "metadata")} for a in assets]}
    from .store import atomic_json
    atomic_json(target.with_suffix(".json"), metadata)
    shot.update(image=relative(path, target), is_test=is_test, status="ready", error="", image_metadata=metadata)
    return target
