import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg und ffprobe erforderlich")
class AudioConversionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.lib = server.Library(root / "Test.library")
        (self.lib.path / "images").mkdir(parents=True)
        (self.lib.path / "metadata.json").write_text(json.dumps({"folders": [{"id": "music", "name": "Musik"}]}))
        for mock in (patch.object(server, "UPLOAD_DIR", root / "uploads"),
                     patch.object(server.REG, "pick", return_value=self.lib),
                     patch.object(server, "eagle_open_library", return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def source(self, name, args):
        path = self.lib.path.parent / name
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args, str(path)], check=True)
        _, item = server.add_file(self.lib, path, name, "music")
        return item

    def convert(self, item, fmt):
        return server.convert_audio({"id": item, "lib": server.lib_key(self.lib.path), "format": fmt})

    def test_formats_and_import(self):
        tone = ["-f", "lavfi", "-i", "sine=frequency=523.25:sample_rate=44100:duration=1"]
        video = ["-f", "lavfi", "-i", "color=size=64x64:duration=1", "-c:v", "mpeg4"]
        for name, codec in [("take.AIF", "pcm_s24be"), ("take.aiff", "pcm_s16be"), ("aac.m4a", "aac"),
                            ("lossless.m4a", "alac"), ("clip.mp4", "aac"), ("take.flac", "flac")]:
            with self.subTest(name=name):
                item_id = self.source(name, tone + (video if name.endswith(".mp4") else []) + ["-ac", "2", "-c:a", codec])
                src = Path(self.lib.get()["items"][item_id]["_main"])
                before = hashlib.sha256(src.read_bytes()).digest()
                for fmt in ["wav", "m4a"]:
                    result = self.convert(item_id, fmt)
                    item = self.lib.get()["items"][result["id"]]
                    self.assertEqual(item["folders"], ["music"])
                    streams = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                        "-of", "json", item["_main"]]))["streams"]
                    self.assertEqual(len(streams), 1)
                    track = streams[0]
                    self.assertEqual((track["sample_rate"], track["channels"]), ("48000", 2))
                    if fmt == "wav":
                        self.assertEqual((track["codec_name"], track["bits_per_sample"]), ("pcm_s16le", 16))
                    else:
                        self.assertEqual((track["codec_name"], track["profile"]), ("aac", "LC"))
                self.assertEqual(hashlib.sha256(src.read_bytes()).digest(), before)

    def test_silent_video_has_no_output_item(self):
        item = self.source("stumm.mp4", ["-f", "lavfi", "-i", "color=size=64x64:duration=1", "-c:v", "mpeg4"])
        with self.assertRaisesRegex(ValueError, "Tonspur"):
            self.convert(item, "wav")
        self.assertEqual(list(self.lib.get(force=True)["items"]), [item])
        self.assertEqual(list(server.UPLOAD_DIR.iterdir()), [])
