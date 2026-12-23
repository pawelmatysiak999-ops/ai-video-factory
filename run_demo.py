"""Build the real one-minute assembly test. Does not download models."""
import argparse
import json

from ai_video_factory.assets import create_test_library
from ai_video_factory.media import export_video, inspect_video
from ai_video_factory.narration import narrate
from ai_video_factory.service import compose_selected, create_demo
from ai_video_factory.store import ROOT, atomic_json, project_lock


def main():
    path, p = create_demo()
    print(f"Projekt: {path}", flush=True)
    with project_lock(path):
        create_test_library(path, p)
        errors = compose_selected(path, p, [s["id"] for s in p["shots"]], lambda n,t: print(t, flush=True))
        if errors: raise RuntimeError(errors)
        narrate(path, p, progress=lambda n,t: print(t, flush=True))
        film = export_video(path, p, progress=lambda n,t: print(t, flush=True))
        report = inspect_video(film, decode=True)
        assert report["has_1080p"] and report["h264"] and report["aac"], report
        assert abs(report["duration"]-60) < 0.1, report
        assert len(p["shots"]) == 12
        assert all(4 <= s["duration"] <= 8 for s in p["shots"]), [s["duration"] for s in p["shots"]]
        report.update(project=str(path), film=str(film), shot_count=len(p["shots"]),
                      is_test=True, audio_provider=p["audio"]["provider"], audio_sync=p["audio"]["sync"],
                      shot_durations=[round(s["duration"], 3) for s in p["shots"]])
        atomic_json(ROOT / "logs" / "demo-report.json", report)
        print(json.dumps(report, indent=2, ensure_ascii=True), flush=True)


if __name__ == "__main__": main()
