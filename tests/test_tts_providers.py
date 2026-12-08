import base64
import json
import unittest
from unittest.mock import patch

import app
import narrador
import tts_providers as providers


class ProviderTests(unittest.TestCase):
    def test_cloud_chunks_fit_in_utf8_byte_limit_without_losing_text(self):
        phrase = "Olá, narração! 😀 "
        source = (phrase * 500).strip()
        chunks = list(providers.split_text(source))
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk.encode()) <= 3_800 for chunk in chunks))
        self.assertEqual(" ".join(chunks), source)

    @patch.object(providers, "_post")
    def test_cloud_engine_uses_only_its_own_endpoint_and_credentials(self, post):
        config = providers.ProviderConfig("azure", "pt-BR-FranciscaNeural", "fake-azure", "brazilsouth")
        post.return_value = b"mp3"
        self.assertEqual(providers.cloud_audio(config, "A < B & C"), b"mp3")
        url, headers, body = post.call_args.args
        self.assertEqual(url, "https://brazilsouth.tts.speech.microsoft.com/cognitiveservices/v1")
        self.assertEqual(headers["Ocp-Apim-Subscription-Key"], "fake-azure")
        self.assertIn(b"A &lt; B &amp; C", body)

        config = providers.ProviderConfig("google", "pt-BR-Neural2-A", "fake-token", "projeto-teste")
        post.return_value = json.dumps({"audioContent": base64.b64encode(b"mp3").decode()}).encode()
        self.assertEqual(providers.cloud_audio(config, "Olá!"), b"mp3")
        url, headers, body = post.call_args.args
        self.assertEqual(url, "https://texttospeech.googleapis.com/v1/text:synthesize")
        self.assertEqual(headers["Authorization"], "Bearer fake-token")
        self.assertEqual(headers["x-goog-user-project"], "projeto-teste")
        self.assertEqual(json.loads(body)["voice"]["name"], "pt-BR-Neural2-A")

        config = providers.ProviderConfig("elevenlabs", "exampleVoice12345", "fake-eleven")
        post.return_value = b"mp3"
        self.assertEqual(providers.cloud_audio(config, "Olá!"), b"mp3")
        url, headers, body = post.call_args.args
        self.assertEqual(url.split("?")[0], "https://api.elevenlabs.io/v1/text-to-speech/exampleVoice12345")
        self.assertEqual(headers["xi-api-key"], "fake-eleven")
        self.assertEqual(json.loads(body)["model_id"], "eleven_multilingual_v2")

    def test_paid_provider_requires_credentials_in_each_request(self):
        form = {
            "content": "Texto de teste",
            "engine": "azure",
            "voice": "pt-BR-AntonioNeural",
            "provider_key": "fake-secret",
            "provider_region": "brazilsouth",
        }

        async def fake_builder(_source, output_path, voice, *, synthesizer):
            self.assertEqual(voice, "pt-BR-AntonioNeural")
            self.assertEqual(synthesizer.config.engine, "azure")
            self.assertNotIn("fake-secret", repr(synthesizer.config))
            output_path.write_bytes(b"fake-mp3")

        client = app.app.test_client()
        with patch.object(narrador, "build_text_narration", fake_builder):
            response = client.post("/api/text-narrations", data=form)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(b"fake-secret", response.data)
            self.assertNotIn("Set-Cookie", response.headers)

            del form["provider_key"]
            response = client.post("/api/text-narrations", data=form)
            self.assertEqual(response.status_code, 400)

    def test_azure_region_cannot_override_the_provider_host(self):
        with self.assertRaises(providers.ProviderError):
            providers.provider_config({
                "engine": "azure",
                "voice": "pt-BR-AntonioNeural",
                "provider_key": "fake-key",
                "provider_region": "azure.example.test/",
            })
