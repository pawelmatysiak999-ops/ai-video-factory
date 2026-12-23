import io
import unittest
from unittest.mock import patch

from ai_video_factory.doctor import check_dependencies, check_services


class DoctorTests(unittest.TestCase):
    def test_missing_ffmpeg_is_reported(self):
        with (patch("ai_video_factory.doctor.importlib.util.find_spec", return_value=object()),
              patch("ai_video_factory.media.ffmpeg", side_effect=RuntimeError)):
            results = check_dependencies()
        self.assertTrue(all(ok for ok, _ in results[:3]))
        self.assertFalse(results[-1][0])

    def test_services_are_checked_independently(self):
        settings = {"comfy_url": "http://localhost:8188", "ollama_url": "http://localhost:11434"}
        with patch("ai_video_factory.doctor.open_local", side_effect=[io.BytesIO(b"{}"), OSError()]) as request:
            results = check_services(settings)
        self.assertEqual([ok for ok, _ in results], [True, False])
        self.assertEqual(request.call_count, 2)

    def test_remote_endpoint_is_rejected(self):
        results = check_services({"comfy_url": "https://example.com", "ollama_url": "https://example.com"})
        self.assertEqual([ok for ok, _ in results], [False, False])


if __name__ == "__main__":
    unittest.main()
