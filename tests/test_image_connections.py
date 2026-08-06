import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server


class ImageConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store_path = Path(self.temp.name) / "image_connections.json"
        self.patches = [
            patch.object(server, "IMAGE_CONNECTIONS_FILE", self.store_path),
            patch.object(server, "IMAGE_KEY", ""),
            patch.object(server, "IMAGE_BASE", "https://example.test/v1"),
            patch.object(server, "IMAGE_MODEL", "gpt-image2-1K"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_remote_models_receive_all_registered_ratios(self):
        models = server.normalize_remote_models({"data": [
            {"id": "gpt-image2-4K-Stable"},
            {"id": "nano-banana-2"},
        ]})
        self.assertEqual(models[0]["ratios"], ["1:1", "5:4", "9:16", "21:9", "16:9", "4:3", "2:3"])
        self.assertIn("1:8", models[1]["ratios"])
        self.assertIn("8:1", models[1]["ratios"])

    def test_remote_ratio_metadata_takes_precedence(self):
        models = server.normalize_remote_models({"data": [{
            "id": "custom-image", "supported_aspect_ratios": ["2:1", "1:2"]
        }]})
        self.assertEqual(models[0]["ratios"], ["2:1", "1:2"])

    def test_multiple_keys_keep_separate_models_and_hide_secrets(self):
        def remote(_url, **kwargs):
            token = kwargs["headers"]["Authorization"]
            model = "gpt-image2-1K" if token.endswith("key-one") else "nano-banana-2"
            return 200, {"data": [{"id": model}]}

        with patch.object(server, "request_remote", side_effect=remote):
            first = server.save_image_connection({
                "name": "主连接", "base_url": "https://one.test/v1", "api_key": "key-one", "active": True,
            })
            second = server.save_image_connection({
                "name": "备用连接", "base_url": "https://two.test/v1", "api_key": "key-two",
            })

        public = server.image_connections_public()
        serialized = json.dumps(public, ensure_ascii=False)
        self.assertEqual(len(public["connections"]), 2)
        self.assertNotIn("key-one", serialized)
        self.assertNotIn("key-two", serialized)
        self.assertEqual(first["models"][0]["id"], "gpt-image2-1K")
        self.assertEqual(second["models"][0]["id"], "nano-banana-2")
        self.assertEqual(server.find_image_connection(model_id="nano-banana-2")["name"], "备用连接")

    def test_activate_and_delete_connection(self):
        with patch.object(server, "request_remote", return_value=(200, {"data": [{"id": "gpt-image2-1K"}]})):
            first = server.save_image_connection({
                "name": "连接一", "base_url": "https://one.test/v1", "api_key": "one", "active": True,
            })
            second = server.save_image_connection({
                "name": "连接二", "base_url": "https://two.test/v1", "api_key": "two",
            })
        server.set_active_image_connection(second["id"])
        self.assertEqual(server.image_connections_public()["active_connection_id"], second["id"])
        server.delete_image_connection(second["id"])
        self.assertEqual(server.image_connections_public()["active_connection_id"], first["id"])


if __name__ == "__main__":
    unittest.main()
