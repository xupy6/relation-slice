import json
import os
import tempfile
import unittest
from unittest import mock

from app.main import app
from app.rate_limit import limiter
from fastapi.testclient import TestClient


class ApiResponseTest(unittest.TestCase):
    def setUp(self):
        limiter.reset()
        self.client = TestClient(app)

    def test_health_returns_standard_success(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"code": 0, "data": {"status": "ok"}})

    def test_upload_returns_standard_success(self):
        sample = {
            "chat_messages": [
                {
                    "sender": "Alice",
                    "content": "Lunch?",
                    "timestamp": "2026-08-25 12:00:00",
                }
            ]
        }

        response = self.client.post(
            "/api/upload",
            files={"file": ("chat.json", json.dumps(sample).encode("utf-8"), "application/json")},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["data"]["chat_messages"][0]["sender"], "Alice")
        self.assertEqual(payload["data"]["summary"]["total"], 1)

    def test_upload_returns_standard_error(self):
        response = self.client.post(
            "/api/upload",
            files={"file": ("chat.unsupported", b"not a chat file", "application/octet-stream")},
        )

        self.assertEqual(response.status_code, 400)
        payload = response.json()
        self.assertEqual(payload["code"], 400)
        self.assertIn("不支持的文件类型", payload["message"])

    def test_voice_profile_requires_consent_and_falls_back_without_service(self):
        audio = b"RIFF" + b"\x00" * 4096
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(
            os.environ, {"VOICE_SERVICE_URL": "", "VOICE_DATA_DIR": temp_dir}
        ):
            rejected = self.client.post(
                "/api/clone/voice/profile",
                files={"audio": ("ref.wav", audio, "audio/wav")},
                data={"transcript": "你好", "consent": "false"},
            )
            self.assertEqual(rejected.status_code, 400)

            created = self.client.post(
                "/api/clone/voice/profile",
                files={"audio": ("ref.wav", audio, "audio/wav")},
                data={"transcript": "你好", "consent": "true"},
            )
            self.assertEqual(created.status_code, 200)
            data = created.json()["data"]
            self.assertEqual(data["status"], "pending_service")
            self.assertTrue(data["voice_id"])

            synth = self.client.post(
                "/api/clone/voice", json={"text": "你好", "voice_id": data["voice_id"], "profile": {}}
            )
            self.assertEqual(synth.json()["data"]["status"], "reserved")

            deleted = self.client.delete(f"/api/clone/voice/profile/{data['voice_id']}")
            self.assertEqual(deleted.status_code, 200)
            self.assertTrue(deleted.json()["data"]["deleted"])


if __name__ == "__main__":
    unittest.main()
