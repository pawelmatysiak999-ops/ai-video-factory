"""Generate original, deterministic illustrations for the public documentation."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw, ImageFont
from ai_video_factory.art_direction import draw_actor, layout_guide, PALETTE

ROOT = Path(__file__).resolve().parents[1]

def main():
    profile_dir = ROOT / "profiles" / "quiet-lines-v1"
    refs = profile_dir / "references"
    refs.mkdir(exist_ok=True)
    profile_file = profile_dir / "profile.json"
    profile = json.loads(profile_file.read_text(encoding="utf-8-sig"))
    profile["references"] = []
    for i, scene in enumerate(("station", "workbench"), 1):
        image = layout_guide(scene)
        d = ImageDraw.Draw(image)
        # Original geometric studies, rendered without external images.
        for n in range(3):
            x = 170 + n * 125
            d.rounded_rectangle((x, 430, x+85, 550), radius=12,
                                fill=PALETTE["teal"] if n == 1 else PALETTE["light"],
                                outline=PALETTE["line"], width=4)
            d.line((x+15, 455, x+70, 455), fill=PALETTE["line"], width=3)
        file = refs / f"user_style_{i:02}.png"
        image.save(file)
        profile["references"].append({"id": f"ref-{i:02}", "file": file.relative_to(profile_dir).as_posix(),
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(), "approved": True,
            "role": "style_only", "approval_source": "original programmatic illustration",
            "identity_use": False, "composition_use": False})
    profile_file.write_text(json.dumps(profile, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    sheet = Image.new("RGB", (1280, 850), "#101820")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.load_default(size=38)
    small = ImageFont.load_default(size=20)
    draw.text((40, 26), "AI Video Factory", font=title, fill="#EDF4F5")
    draw.text((42, 78), "Original programmatic artwork  /  deterministic pose studies", font=small, fill="#53D6B4")
    for idx, (scene, pose) in enumerate((("station","clipboard"), ("pump","kneel"), ("walkway","cart"), ("workbench","seated"))):
        panel = layout_guide(scene).resize((1920, 1080), Image.Resampling.LANCZOS).convert("RGBA")
        actor = draw_actor(pose).convert("RGBA")
        panel.alpha_composite(actor, (478, 195))
        panel = panel.convert("RGB").resize((580, 326), Image.Resampling.LANCZOS)
        x, y = 40 + (idx % 2)*620, 125 + (idx // 2)*360
        sheet.paste(panel, (x, y))
        draw.text((x, y+330), f"{idx+1:02}  /  {pose.title()}", font=small, fill="#EDF4F5")
    out = ROOT / "docs" / "media" / "pose-studies.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(out)

if __name__ == "__main__":
    main()
