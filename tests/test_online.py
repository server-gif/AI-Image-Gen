"""Online image models (Nano Banana 3, Muse Image 2): the right request goes to each provider, keys stay on
this PC and never reach the page, errors are explained, and pictures land in the gallery like local ones."""
import base64
import io
import json
import unittest
from unittest import mock

from PIL import Image

from tests import _env  # noqa: F401

from app import online, tools
from app.jobs import Job


def _png_b64(size=(64, 96)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class Keys(unittest.TestCase):
    def setUp(self):
        online.KEYS_FILE.unlink(missing_ok=True)

    tearDown = setUp

    def test_saved_on_this_pc_and_never_sent_to_the_page(self):
        online.set_key("google", "  secret-google-key ")
        self.assertTrue(online.has_key("google"))
        self.assertFalse(online.has_key("meta"))
        self.assertEqual(json.loads(online.KEYS_FILE.read_text())["google"], "secret-google-key")
        self.assertNotIn("secret-google-key", json.dumps(online.models_for_ui()))
        ready = {m["id"]: m["ready"] for m in online.models_for_ui()}
        self.assertEqual(ready, {"online-nano-banana-3": True, "online-muse-image-2": False})

    def test_empty_key_removes_it(self):
        online.set_key("meta", "k")
        online.set_key("meta", "")
        self.assertFalse(online.has_key("meta"))

    def test_no_key_no_request(self):
        with mock.patch("httpx.post") as post, self.assertRaisesRegex(RuntimeError, "API key"):
            online.generate("online-muse-image-2", "a cat", online.config.DATA / "x.png")
        post.assert_not_called()


class Requests(unittest.TestCase):
    def setUp(self):
        online.set_key("google", "gk")
        online.set_key("meta", "mk")
        self.out = online.config.DATA / "online-test.png"

    def tearDown(self):
        online.KEYS_FILE.unlink(missing_ok=True)
        self.out.unlink(missing_ok=True)

    def test_nano_banana_3(self):
        body = {"steps": [{"type": "thought"},
                          {"type": "model_output", "content": [{"type": "image", "data": _png_b64()}]}]}
        with mock.patch("httpx.post", return_value=_Resp(200, body)) as post:
            online.generate("online-nano-banana-3", "a red fort", self.out, "landscape")
        url, sent, headers = post.call_args.args[0], post.call_args.kwargs["json"], post.call_args.kwargs["headers"]
        self.assertEqual(url, online.GEMINI_URL)
        self.assertEqual(headers["x-goog-api-key"], "gk")
        self.assertEqual(sent["model"], "gemini-nano-banana-3")
        self.assertEqual(sent["input"], [{"type": "text", "text": "a red fort"}])
        self.assertEqual(sent["response_format"]["aspect_ratio"], "16:9")
        with Image.open(self.out) as im:
            self.assertEqual((im.format, im.size), ("PNG", (64, 96)))

    def test_muse_image_2(self):
        with mock.patch("httpx.post", return_value=_Resp(200, {"data": [{"b64_json": _png_b64()}]})) as post:
            online.generate("online-muse-image-2", "a blue door", self.out, "portrait")
        sent, headers = post.call_args.kwargs["json"], post.call_args.kwargs["headers"]
        self.assertEqual(post.call_args.args[0], "https://api.meta.ai/v1/images/generations")
        self.assertEqual(headers["Authorization"], "Bearer mk")
        self.assertEqual((sent["model"], sent["n"], sent["size"]), ("muse-image-2.0", 1, "1024x1536"))
        self.assertTrue(self.out.exists())

    def test_errors_are_explained(self):
        for status, words in ((401, "refused the API key"), (429, "used up"), (400, "bad prompt")):
            with mock.patch("httpx.post", return_value=_Resp(status, {"error": {"message": "bad prompt"}})):
                with self.assertRaisesRegex(RuntimeError, words):
                    online.generate("online-nano-banana-3", "x y", self.out)

    def test_blocked_prompt(self):
        with mock.patch("httpx.post", return_value=_Resp(200, {"steps": []})):
            with self.assertRaisesRegex(RuntimeError, "didn't return a picture"):
                online.generate("online-nano-banana-3", "x y", self.out)


class InTheGallery(unittest.TestCase):
    def setUp(self):
        online.set_key("meta", "mk")

    def tearDown(self):
        online.KEYS_FILE.unlink(missing_ok=True)

    def test_each_picture_saved_like_local_ones(self):
        job = Job(kind="image", title="t", fn=lambda j: None, info={"total": 4, "done": 0})
        resp = _Resp(200, {"data": [{"b64_json": _png_b64()}]})
        with mock.patch("httpx.post", return_value=resp) as post, \
                mock.patch.object(tools.image_engine, "generate") as local, \
                mock.patch.object(tools, "ensure_boost") as boost:
            out = tools.make_images(job, ["a cat", "a dog"], model_id="online-muse-image-2", style="anime", count=2)
        local.assert_not_called()
        boost.assert_not_called()          # no local downloads for online pictures
        self.assertEqual(post.call_count, 4)
        self.assertIn("a cat, ", post.call_args_list[0].kwargs["json"]["prompt"])   # style words added
        self.assertEqual(job.info["done"], 4)
        items = out["items"]
        self.assertEqual([i["prompt"] for i in items], ["a cat", "a cat", "a dog", "a dog"])
        self.assertTrue(all(i["online"] and i["model_name"].startswith("Muse Image 2") for i in items))
        for i in items:
            self.assertTrue((tools._dir("image") / f"{i['id']}.png").exists())


if __name__ == "__main__":
    unittest.main()
