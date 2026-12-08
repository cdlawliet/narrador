"""Configuração e chamadas dos motores de voz alternativos."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.sax.saxutils import escape


EDGE_VOICES = {
    "pt-BR-FranciscaNeural": "Francisca",
    "pt-BR-AntonioNeural": "Antonio",
    "pt-BR-ThalitaMultilingualNeural": "Thalita",
}
DEFAULT_EDGE_VOICE = "pt-BR-FranciscaNeural"
GOOGLE_VOICES = {
    "pt-BR-Neural2-A": "Neural2 A",
    "pt-BR-Neural2-B": "Neural2 B",
    "pt-BR-Neural2-C": "Neural2 C",
    "pt-BR-Chirp3-HD-Zephyr": "Chirp 3 HD · Zephyr",
    "pt-BR-Chirp3-HD-Zubenelgenubi": "Chirp 3 HD · Zubenelgenubi",
}
PIPER_VOICE = "pt_BR-cadu-medium"
PIPER_MODEL_DIR = Path(os.environ.get("NARRADOR_PIPER_MODELS", "models/piper"))
MAX_CHUNK_BYTES = 3_800
MAX_AUDIO_BYTES = 16 * 1024 * 1024


class ProviderError(Exception):
    """Mensagem segura para apresentar sem expor dados da conta."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def piper_available() -> bool:
    return (
        importlib.util.find_spec("piper") is not None
        and (PIPER_MODEL_DIR / f"{PIPER_VOICE}.onnx").is_file()
        and (PIPER_MODEL_DIR / f"{PIPER_VOICE}.onnx.json").is_file()
    )


def provider_catalog() -> dict:
    return {
        "edge": {
            "label": "Microsoft Edge", "voices": EDGE_VOICES, "defaultVoice": DEFAULT_EDGE_VOICE,
        },
        "piper": {
            "label": "Piper (local)",
            "voices": {PIPER_VOICE: "Cadu"},
            "available": piper_available(),
        },
        "azure": {
            "label": "Azure Speech", "voices": EDGE_VOICES, "account": True,
            "defaultVoice": DEFAULT_EDGE_VOICE,
        },
        "google": {"label": "Google Cloud", "voices": GOOGLE_VOICES, "account": True},
        "elevenlabs": {"label": "ElevenLabs", "voices": {}, "account": True},
    }


@dataclass(frozen=True)
class ProviderConfig:
    engine: str
    voice: str
    key: str = field(default="", repr=False)
    location: str = ""


def provider_config(form) -> ProviderConfig:
    engine = form.get("engine", "edge")
    voice = form.get("voice", "").strip()
    catalog = provider_catalog()
    if engine not in catalog:
        raise ProviderError("Selecione um motor de voz válido.", 400)
    if not voice:
        raise ProviderError("Selecione uma voz.", 400)
    if engine == "elevenlabs":
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", voice):
            raise ProviderError("Informe um ID de voz válido do ElevenLabs.", 400)
    elif voice not in catalog[engine]["voices"]:
        raise ProviderError("A voz selecionada não está disponível neste motor.", 400)

    if engine == "piper" and not catalog[engine]["available"]:
        raise ProviderError("Instale o Piper e o modelo Cadu no servidor para usar este motor.", 503)
    if not catalog[engine].get("account"):
        return ProviderConfig(engine, voice)

    key = form.get("provider_key", "").strip()
    if not re.fullmatch(r"[!-~]{1,8192}", key):
        raise ProviderError("Preencha a chave de API ou o token nas configurações.", 400)
    location = ""
    if engine == "azure":
        location = form.get("provider_region", "").strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9]{1,39}", location):
            raise ProviderError("Informe a região do recurso Azure Speech.", 400)
    elif engine == "google":
        location = form.get("provider_project", "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30}", location):
            raise ProviderError("Informe o ID ou número do projeto Google Cloud.", 400)
    return ProviderConfig(engine, voice, key, location)


def split_text(text: str):
    """Respeita o limite em bytes dos provedores e prefere fronteiras de frases."""
    while len(text.encode("utf-8")) > MAX_CHUNK_BYTES:
        window = text.encode("utf-8")[:MAX_CHUNK_BYTES].decode("utf-8", errors="ignore")
        sentence_breaks = list(re.finditer(r"[.!?…]\s+|\n\n", window))
        if sentence_breaks and sentence_breaks[-1].end() >= len(window) // 2:
            end = sentence_breaks[-1].end()
        else:
            end = max(window.rfind(" "), window.rfind("\n")) + 1 or len(window)
        if chunk := text[:end].strip():
            yield chunk
        text = text[end:].lstrip()
    if text:
        yield text


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_error_object(error: HTTPError) -> dict:
    try:
        payload = json.loads(error.read(8_192))
    except (ValueError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _elevenlabs_payment_message(error: HTTPError) -> str:
    payload = _read_error_object(error)
    detail = payload.get("detail", payload)
    if isinstance(detail, dict):
        reason = detail.get("code") or detail.get("status") or detail.get("type")
        if reason in ("insufficient_credits", "quota_exceeded"):
            return "O ElevenLabs informou créditos insuficientes. Confira o saldo e o limite da chave de API."
        if reason in ("paid_plan_required", "subscription_required", "voice_access_denied"):
            return "O ElevenLabs restringiu esta voz ou recurso ao plano pago. Teste uma voz nativa disponível na sua conta."
    return (
        "O ElevenLabs recusou a síntese (HTTP 402). No plano Free, teste uma voz nativa "
        "da sua conta. Confira também o saldo e o limite da chave de API."
    )


def _google_access_message(error: HTTPError) -> str:
    if error.code == 401:
        return "O Google Cloud rejeitou o token. Gere outro com gcloud auth print-access-token."

    payload = _read_error_object(error).get("error")
    messages = {
        "SERVICE_DISABLED": "A Cloud Text-to-Speech API está desativada no projeto informado.",
        "BILLING_DISABLED": "Vincule uma conta de faturamento ativa ao projeto Google Cloud.",
        "USER_PROJECT_DENIED": "A conta do token precisa da função Service Usage Consumer no projeto informado.",
        "CONSUMER_INVALID": "O Google Cloud não reconheceu o projeto informado. Confira o ID do projeto.",
        "ACCESS_TOKEN_SCOPE_INSUFFICIENT": "O token precisa do escopo cloud-platform. Gere outro com a CLI do Google Cloud.",
    }
    details = payload.get("details") if isinstance(payload, dict) else None
    if isinstance(details, list):
        for detail in details:
            if isinstance(detail, dict):
                reason = detail.get("reason")
                if isinstance(reason, str) and reason in messages:
                    return f"{messages[reason]} ({reason})"
    return "O Google Cloud negou a operação (HTTP 403). Confira o IAM da conta e o faturamento do projeto."


def _post(url: str, headers: dict, body: bytes) -> bytes:
    request = Request(url, data=body, headers=headers)
    try:
        with build_opener(NoRedirect()).open(request, timeout=45) as response:
            audio = response.read(MAX_AUDIO_BYTES + 1)
    except HTTPError as exc:
        if exc.code in (401, 403) and url.startswith("https://texttospeech.googleapis.com/"):
            with exc:
                message = _google_access_message(exc)
            raise ProviderError(message, exc.code) from None
        if exc.code == 402 and url.startswith("https://api.elevenlabs.io/"):
            with exc:
                message = _elevenlabs_payment_message(exc)
            raise ProviderError(message, 402) from None
        if exc.code in (401, 403):
            raise ProviderError(
                "O provedor recusou o acesso. Confira a credencial, as permissões e a configuração da conta.",
                403,
            ) from None
        if exc.code == 429:
            raise ProviderError("O provedor atingiu um limite de uso. Confira a cota da conta.", 429) from None
        if exc.code == 404:
            raise ProviderError("O provedor não encontrou a voz ou o recurso configurado.", 400) from None
        raise ProviderError(f"O provedor não gerou o áudio (HTTP {exc.code}).") from None
    except (URLError, OSError):
        raise ProviderError("Não foi possível conectar ao provedor de voz.") from None
    if not audio or len(audio) > MAX_AUDIO_BYTES:
        raise ProviderError("O provedor retornou um arquivo de áudio inválido.")
    return audio


def cloud_audio(config: ProviderConfig, text: str) -> bytes:
    if config.engine == "azure":
        body = (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="pt-BR">'
            f'<voice name="{config.voice}">{escape(text)}</voice></speak>'
        )
        return _post(
            f"https://{config.location}.tts.speech.microsoft.com/cognitiveservices/v1",
            {
                "Ocp-Apim-Subscription-Key": config.key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                "User-Agent": "Narrador",
            },
            body.encode(),
        )
    if config.engine == "google":
        response = _post(
            "https://texttospeech.googleapis.com/v1/text:synthesize",
            {
                "Authorization": f"Bearer {config.key}",
                "x-goog-user-project": config.location,
                "Content-Type": "application/json",
            },
            json.dumps({
                "input": {"text": text},
                "voice": {"languageCode": "pt-BR", "name": config.voice},
                "audioConfig": {"audioEncoding": "MP3"},
            }).encode(),
        )
        try:
            return base64.b64decode(json.loads(response)["audioContent"], validate=True)
        except (KeyError, TypeError, ValueError):
            raise ProviderError("O Google Cloud retornou uma resposta de áudio inválida.") from None

    if config.engine != "elevenlabs":
        raise ProviderError("Motor de voz inválido.", 400)
    return _post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{config.voice}?output_format=mp3_44100_128",
        {"xi-api-key": config.key, "Content-Type": "application/json"},
        json.dumps({"text": text, "model_id": "eleven_multilingual_v2"}).encode(),
    )


class PiperSynthesizer:
    def __init__(self) -> None:
        self.model = None

    def wav_audio(self, text: str) -> bytes:
        from piper import PiperVoice

        if self.model is None:
            self.model = PiperVoice.load(PIPER_MODEL_DIR / f"{PIPER_VOICE}.onnx")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as output:
            self.model.synthesize_wav(text, output)
        return buffer.getvalue()
