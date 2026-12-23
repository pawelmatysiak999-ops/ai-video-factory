"""Generate three real SDXL backgrounds, then pause for visual QA/approval.

The same original temporary robot is retained, so the output remains TEST.
Use --finish after inspecting generated PNGs to compose, narrate and export.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai_video_factory.assets import create_test_library
from ai_video_factory.comfy import ComfyClient
from ai_video_factory.media import export_video, inspect_video
from ai_video_factory.narration import narrate
from ai_video_factory.service import compose_selected, create_demo, generate_selected
from ai_video_factory.store import ROOT, atomic_json, config, load_project, project_lock, save_project


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--finish", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8188")
    args = parser.parse_args()
    report_file = ROOT / "logs" / "comfy-demo-report.json"
    if args.finish:
        report = json.loads(report_file.read_text(encoding="utf-8"))
        path = Path(report["project"])
        p = load_project(path)
        with project_lock(path):
            generated = [a for a in p["library"] if a["source"] == "comfyui-sdxl-lightning-4step"]
            if len(generated) != 3: raise RuntimeError("Oczekiwano trzech sprawdzonych teł.")
            by_setting = {}
            for shot in p["shots"]:
                if shot["id"] in ("S001", "S004", "S009"):
                    by_setting[shot["setting"]] = shot["background_asset_id"]
            for asset in generated:
                asset["approved"] = True
                asset["metadata"]["reviewed_by"] = "agent-visual-QA"
            for shot in p["shots"]:
                shot["background_asset_id"] = by_setting[shot["setting"]]
            save_project(path, p)
            errors = compose_selected(path, p, [s["id"] for s in p["shots"]], lambda n,t: print(t,flush=True))
            if errors: raise RuntimeError(errors)
            narrate(path, p, progress=lambda n,t: print(t,flush=True))
            film = export_video(path, p, progress=lambda n,t: print(t,flush=True))
            video = inspect_video(film, decode=True)
            assert video["has_1080p"] and video["h264"] and video["aac"] and abs(video["duration"]-60) < 0.1
            report.update(status="PASS", film=str(film), shot_count=12, unique_ai_backgrounds=3, is_test=True,
                          note="Real local SDXL backgrounds with original temporary robot/prop; output remains TEST", video=video)
            atomic_json(report_file, report)
            print(json.dumps(report, indent=2),flush=True)
    else:
        cfg = config() | {"comfy_url": args.url, "comfy_timeout": 600}
        ComfyClient(args.url).check(cfg["checkpoint"])
        path, p = create_demo()
        p["topic"] = "Nori and the Rooftop Seed — SDXL TEST"
        with project_lock(path):
            create_test_library(path, p)
            errors = generate_selected(path, p, ["S001", "S004", "S009"], cfg, lambda n,t: print(t,flush=True))
            report = {"status":"AWAITING_VISUAL_QA" if not errors else "ERROR", "project":str(path), "url":args.url, "errors":errors,
                      "backgrounds":[str(path/a["file"]) for a in p["library"] if a["source"] == "comfyui-sdxl-lightning-4step"]}
            atomic_json(report_file, report)
            print(json.dumps(report, indent=2),flush=True)
            if errors: raise RuntimeError(errors)


if __name__ == "__main__": main()
