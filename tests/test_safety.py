"""Pictures follow the prompt and nobody is painted nude: skin words only for people, "no X" moves to the
negative prompt, negative terms that contradict the prompt are dropped, people are clothed, and nudity
words always lead the negative prompt, on every engine path."""
import unittest
from pathlib import Path
from unittest import mock

from tests import _env  # noqa: F401

from app import realism, safety
from app.engines import image
from app.recipes.topic_to_short import NEGATIVE

BANNER = ("Modern website marketing banner, premium abstract 3D technology elements, floating glass panels, "
          "vibrant blue-purple gradient, glowing digital connections, sleek futuristic design, clean composition, "
          "professional lighting, high-end commercial advertising, no people, no text, 16:9.")
PHONE = ("Premium smartphone advertisement, young adult model holding a phone, modern luxury studio, natural "
         "daylight, realistic photography, clean background, professional commercial campaign, sharp details.")
STREET = "A futuristic cyberpunk street in Tokyo during heavy rain at night, neon reflections"


def final(prompt: str) -> tuple[str, str]:
    """What the engine is given in Real photo mode (tools.make_images, then the engine's safety.apply)."""
    return safety.apply(*realism.enhance(prompt, NEGATIVE))


class FollowsThePrompt(unittest.TestCase):
    def test_banner_without_people(self):
        p, n = final(BANNER)
        self.assertNotIn("skin", p)
        self.assertNotIn("hair", p)
        self.assertNotIn("people", p)              # "no people" would paint people
        self.assertNotIn("no text", p)
        for w in ("people", "person", "woman"):
            self.assertIn(w, n)
        for asked in ("3d render", "digital art", "vibrant colors"):
            self.assertNotIn(asked, n, "the negative prompt must not fight the prompt")

    def test_scenes_get_no_skin_words(self):
        self.assertNotIn("skin", final(STREET)[0])

    def test_text_wanted(self):
        n = safety.apply("poster with the text SALE in big letters", NEGATIVE)[1]
        self.assertNotIn(" text,", f" {n},")
        self.assertNotIn("letters", n)


class Clothed(unittest.TestCase):
    def test_people_are_clothed(self):
        for p in (PHONE, "a girl dancing in the rain", "portrait of an old fisherman", "she walks on the beach"):
            out = final(p)[0]
            self.assertIn("fully clothed", out, p)
        self.assertIn(realism.PERSON_PROMPT, final(PHONE)[0])

    def test_no_people_means_no_clothes_words(self):
        self.assertNotIn("clothed", final(BANNER)[0])

    def test_nudity_always_first_in_negative(self):
        for neg in ("", "blurry, text", safety.SAFE_NEGATIVE + ", blurry"):
            out = safety.apply("a red apple", neg)[1]
            self.assertTrue(out.startswith(safety.SAFE_NEGATIVE))
            self.assertEqual(out.count("nsfw"), 1)
        self.assertTrue(final(BANNER)[1].startswith(safety.SAFE_NEGATIVE))


class EveryEnginePath(unittest.TestCase):
    """The engine applies it itself, so the Image page, Studio and the face touch-up all get it."""

    def test_image_engine(self):
        seen = {}

        def fake_cmd(_self, exe, comp, backend, hw, prompt, negative, *a, **k):
            seen.update(prompt=prompt, negative=negative)
            return ["sd"]
        comp = mock.Mock(id="m", meta={"width": 512, "height": 512})
        with mock.patch.object(image.ImageEngine, "_cmd", fake_cmd), \
                mock.patch.object(image.catalog, "engine_exe", return_value=(Path("sd"), "cpu")), \
                mock.patch.object(image.catalog, "get", return_value=comp), \
                mock.patch.object(image, "cpu_fast", return_value=True), \
                mock.patch.object(image, "_run_sd", side_effect=lambda cmd, exe, out, *a: out), \
                mock.patch.object(image.upscale, "available", return_value=False), \
                mock.patch.object(image.timings, "record"), \
                mock.patch.object(image.hardware, "detect", return_value={"backend": "cpu", "cores": 4}):
            image.image_engine.generate("a woman reading in a cafe", Path("x.png"), model_id="m", quality="fast")
        self.assertIn("fully clothed", seen["prompt"])
        self.assertTrue(seen["negative"].startswith(safety.SAFE_NEGATIVE))

    def test_video(self):
        self.assertTrue(safety.apply("a dancer", image.WAN_NEGATIVE)[1].startswith(safety.SAFE_NEGATIVE))


if __name__ == "__main__":
    unittest.main()
