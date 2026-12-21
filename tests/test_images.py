"""Picture speed: the speed-up files ship with One-click setup and are fetched on demand; several prompts
make one job that paints them one after another; "fast" quality skips the slow extras."""
import unittest
from pathlib import Path
from unittest import mock

from tests import _env  # noqa: F401

from app import catalog, config, realism, tools, upscale
from app.engines import image


class SpeedUpFiles(unittest.TestCase):
    def test_in_one_click_setup_on_every_pc(self):
        for hw in ({"backend": "cpu", "ram_gb": 8}, {"backend": "cuda", "vram_mb": 4096, "ram_gb": 16}):
            self.assertIn("img-boost", catalog.recommended_set(hw))

    def test_files_are_where_the_engines_look(self):
        paths = {config.DATA / (f.extract_to or f.dest) for f in catalog.IMG_BOOST.files}
        self.assertIn(image.LCM_LORA, paths)
        self.assertIn(image.TAESD, paths)
        self.assertIn(realism.FACE_MODEL, paths)
        self.assertIn(upscale.MODEL.parent, paths)
        zip_spec = catalog.IMG_BOOST.files[-1]
        self.assertEqual(set(zip_spec.members), {upscale.MODEL.name, upscale.MODEL.with_suffix(".data").name})

    def test_not_an_image_model(self):
        """It must never be picked as the picture model."""
        self.assertNotIn("img-boost", [c.id for c in catalog.components() if c.kind == "model"])

    def test_ensure_downloads_once_when_missing(self):
        task = {"status": "done", "done": 1, "total": 1}
        with mock.patch.object(catalog.Component, "is_installed", side_effect=[False, True]), \
                mock.patch("app.downloads.downloads.start", return_value=task) as start:
            self.assertTrue(image.ensure_boost())
        start.assert_called_once_with(catalog.IMG_BOOST)

    def test_ensure_does_nothing_when_installed(self):
        with mock.patch.object(catalog.Component, "is_installed", return_value=True), \
                mock.patch("app.downloads.downloads.start") as start:
            self.assertTrue(image.ensure_boost())
        start.assert_not_called()

    def test_failed_download_does_not_fail_the_picture(self):
        task = {"status": "error", "done": 0, "total": 1, "error": "offline"}
        with mock.patch.object(catalog.Component, "is_installed", return_value=False), \
                mock.patch("app.downloads.downloads.start", return_value=task):
            self.assertFalse(image.ensure_boost())


class SeveralPrompts(unittest.TestCase):
    def test_paints_each_prompt_in_order(self):
        comp = catalog.get("img-dreamshaper8")
        job = mock.MagicMock(cancelled=False)
        painted = []

        def fake_generate(prompt, out: Path, **kw):
            painted.append((prompt, kw["quality"]))
            from PIL import Image
            Image.new("RGB", (8, 8)).save(out)
            return out

        with mock.patch.object(catalog.Component, "is_installed", return_value=True), \
                mock.patch.object(tools, "ensure_boost"), \
                mock.patch.object(tools.image_engine, "output_size", return_value=(512, 640)), \
                mock.patch.object(tools.image_engine, "generate", side_effect=fake_generate):
            out = tools.make_images(job, ["a red apple", "a blue car"], model_id=comp.id, count=2,
                                    style="anime", real=False, quality="fast")
        self.assertEqual(len(out["items"]), 4)
        self.assertEqual([p.split(",")[0] for p, _ in painted], ["a red apple"] * 2 + ["a blue car"] * 2)
        self.assertTrue(all(q == "fast" for _, q in painted))
        self.assertEqual([i["prompt"] for i in out["items"]], ["a red apple"] * 2 + ["a blue car"] * 2)


class FastQuality(unittest.TestCase):
    def test_fast_skips_face_touch_up_and_full_decoder(self):
        comp = catalog.get("img-dreamshaper8")
        hw = {"backend": "cpu", "cores": 4, "vram_mb": 0}
        calls = []
        eng = image.ImageEngine()
        with mock.patch.object(image.hardware, "detect", return_value=hw), \
                mock.patch.object(image.catalog, "engine_exe", return_value=(Path("sd-cli.exe"), "cpu")), \
                mock.patch.object(image, "cpu_fast", return_value=True), \
                mock.patch.object(image, "_run_sd", side_effect=lambda cmd, *a, **k: calls.append(cmd) or a[1]), \
                mock.patch.object(image.realism, "can_fix_faces", return_value=True), \
                mock.patch.object(image.realism, "photo_finish"), \
                mock.patch.object(image.upscale, "available", return_value=False), \
                mock.patch.object(eng, "_fix_faces") as faces:
            eng.generate("p", Path("x.png"), negative="n", model_id=comp.id, real=True, quality="fast")
            self.assertIn("--taesd", calls[-1])
            # guidance 1.5 even in fast mode: at 1 the negative prompt (no-nudity words) is ignored
            self.assertEqual(calls[-1][calls[-1].index("--cfg-scale") + 1], "1.5")
            self.assertTrue(calls[-1][calls[-1].index("-n") + 1].startswith("nude, naked, nsfw"))
            faces.assert_not_called()
            eng.generate("p", Path("x.png"), negative="n", model_id=comp.id, real=True, quality="best")
            self.assertNotIn("--taesd", calls[-1])
            faces.assert_called_once()



class FullSpeed(unittest.TestCase):
    def test_never_raises(self):
        config.full_speed(None)                       # this process
        config.full_speed(mock.MagicMock(_handle=0))  # a bad handle is ignored, not an error


class PromptLimit(unittest.TestCase):
    def test_long_prompts_are_refused(self):
        from pydantic import ValidationError
        from app.main import PROMPT_MAX, ImageRequest
        self.assertEqual(PROMPT_MAX, 300)
        ImageRequest(prompt="a" * PROMPT_MAX)
        for bad in ({"prompt": "a" * (PROMPT_MAX + 1)}, {"prompts": ["a" * (PROMPT_MAX + 1)]}):
            with self.assertRaises(ValidationError):
                ImageRequest(**bad)


class CleanFinish(unittest.TestCase):
    def test_no_noise_dots(self):
        """The photo finish must not add grain: it showed up as dots on CPU pictures."""
        import tempfile
        import numpy as np
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "flat.png"
            Image.new("RGB", (256, 256), (128, 128, 128)).save(path)
            realism.photo_finish(path, seed=7)
            centre = np.asarray(Image.open(path), dtype=np.float32)[96:160, 96:160]
            self.assertLess(centre.std(), 0.6)

    def test_mostly_ai_upscaling(self):
        self.assertGreaterEqual(realism.UPSCALE_STRENGTH, 0.8)


if __name__ == "__main__":
    unittest.main()
