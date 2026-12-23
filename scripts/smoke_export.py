"""Exercise the local media pipeline with synthetic audio and original artwork."""
import math
from pathlib import Path
import struct
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw
from ai_video_factory.media import export_video, import_narration, inspect_video
from ai_video_factory.planner import plan
from ai_video_factory.store import create_project, save_project


def main():
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        path, project = create_project("Synthetic smoke test", 1, base=base)
        project["target_seconds"] = 10
        project["shots"] = plan("A light appears.", 10, count=1)
        image = Image.new("RGB", (1920, 1080), "#101820")
        ImageDraw.Draw(image).ellipse((700, 250, 1200, 750), fill="#53D6B4")
        image.save(path / "images" / "frame.png")
        project["shots"][0].update(image="images/frame.png", status="ready")
        audio = base / "tone.wav"
        with wave.open(str(audio), "wb") as out:
            out.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            out.writeframes(b"".join(struct.pack("<h", int(3000*math.sin(2*math.pi*440*i/24000))) for i in range(24000)))
        import_narration(path, project, audio)
        save_project(path, project)
        film = export_video(path, project)
        report = inspect_video(film, decode=True)
        assert report["has_1080p"] and report["h264"] and report["aac"], report
        print("PASS: synthetic MP4 exported and decoded", report["duration"])


if __name__ == "__main__":
    main()
