"""Configuração lida do arquivo .env e das variáveis de ambiente."""

from __future__ import annotations

import hashlib
import hmac
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

Effort = Literal["low", "medium", "high", "xhigh", "max"]
_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_MIN_SECRET_CHARS = 24

KOKORO_MODEL = "kokoro-v1.0.int8.onnx"
KOKORO_VOICES = "voices-v1.0.bin"


def _detect_lan_ip() -> str:
    """IP da interface usada para sair para a rede local (não envia nenhum pacote)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        ip: str = s.getsockname()[0]
    return ip


def normalize_mac(value: str) -> str:
    """Endereço MAC em minúsculas, separado por dois-pontos."""
    digits = "".join(ch for ch in value.lower() if ch in "0123456789abcdef")
    if len(digits) != 12:
        return value.strip().lower()
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


@dataclass(frozen=True)
class Config:
    llm: str
    claude_model: str
    gemini_api_key: str
    gemini_model: str
    gemini_voice: str
    gemini_search: bool
    gemini_idle_s: int
    timezone: str
    default_city: str
    robot_name: str
    claude_effort: Effort
    public_url: str
    port: int
    secret: str
    allowed_devices: frozenset[str]
    whisper_model: str
    whisper_device: str
    whisper_language: str
    tts_engine: str
    kokoro_voice: str
    kokoro_speed: float
    piper_voice_path: Path
    silence_ms: int
    log_mic_levels: bool

    @property
    def scratch_dir(self) -> Path:
        """Pasta de trabalho do Claude Code: vazia, para ele não ler nada do projeto."""
        path = ROOT / ".sessao-claude"
        path.mkdir(exist_ok=True)
        return path

    @property
    def voices_dir(self) -> Path:
        return ROOT / "vozes"

    @property
    def voice_feminine(self) -> bool:
        """As vozes Kokoro femininas começam com 'f' depois do idioma (pf_dora). As do Piper em pt-BR são masculinas."""
        return self.tts_engine == "kokoro" and self.kokoro_voice[1:2] == "f"

    @property
    def ota_path(self) -> str:
        """Caminho de OTA. Com segredo, ele faz parte do caminho e só quem o conhece chega à ponte."""
        return f"/xiaozhi/ota/{self.secret}/" if self.secret else "/xiaozhi/ota/"

    @property
    def websocket_url(self) -> str:
        parts = urlsplit(self.public_url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        return f"{scheme}://{parts.netloc}/xiaozhi/v1/"

    @property
    def ota_url(self) -> str:
        return f"{self.public_url}{self.ota_path}"

    def device_allowed(self, device_id: str) -> bool:
        return not self.allowed_devices or normalize_mac(device_id) in self.allowed_devices

    def device_token(self, device_id: str) -> str:
        """Token do WebSocket para uma placa. Derivado do segredo, então não precisa ser guardado."""
        if not self.secret:
            return ""
        return hmac.new(self.secret.encode(), normalize_mac(device_id).encode(), hashlib.sha256).hexdigest()

    def token_valid(self, device_id: str, authorization: str) -> bool:
        if not self.secret:
            return True
        token = authorization.removeprefix("Bearer ").strip()
        return hmac.compare_digest(token, self.device_token(device_id))


def _public_url(env_url: str, env_host: str, port: int) -> str:
    if env_url:
        parts = urlsplit(env_url.strip())
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise SystemExit(f"PUBLIC_URL inválida: {env_url!r}. Exemplo: https://robo.seudominio.com.br")
        return f"{parts.scheme}://{parts.netloc}"
    if not env_host and Path("/.dockerenv").exists():
        raise SystemExit(
            "Dentro do Docker não é possível descobrir o endereço que a placa deve usar. "
            "Defina PUBLIC_URL no .env, por exemplo http://192.168.0.10:8000 no teste local "
            "ou https://robo.seudominio.com.br na VPS."
        )
    return f"http://{env_host or _detect_lan_ip()}:{port}"


def load_config() -> Config:
    load_dotenv(ROOT / ".env", override=True)
    env = os.environ.get
    llm = env("LLM", "claude").strip().lower()
    if llm not in ("claude", "eco", "gemini"):
        raise SystemExit(f"LLM inválido: {llm!r}. Use 'claude', 'gemini' ou 'eco'.")
    gemini_api_key = env("GEMINI_API_KEY", "").strip()
    if llm == "gemini" and not gemini_api_key:
        raise SystemExit(
            "LLM=gemini precisa de GEMINI_API_KEY no .env. Crie a chave em https://aistudio.google.com/apikey."
        )
    effort = env("PONTE_EFFORT", "low").strip().lower()
    if effort not in _EFFORTS:
        raise SystemExit(f"PONTE_EFFORT inválido: {effort!r}. Use um destes: {', '.join(_EFFORTS)}.")
    voice = env("PIPER_VOICE", "pt_BR-faber-medium").strip()
    tts_engine = env("TTS", "piper").strip().lower()
    if tts_engine not in ("kokoro", "piper"):
        raise SystemExit(f"TTS inválido: {tts_engine!r}. Use 'kokoro' ou 'piper'.")
    port = int(env("PORT", "8000"))
    public_url = _public_url(env("PUBLIC_URL", ""), env("PUBLIC_HOST", "").strip(), port)

    secret = env("PONTE_SEGREDO", "").strip()
    if secret and (len(secret) < _MIN_SECRET_CHARS or not secret.replace("-", "").replace("_", "").isalnum()):
        raise SystemExit(
            f"PONTE_SEGREDO precisa ter pelo menos {_MIN_SECRET_CHARS} caracteres, só com letras, números, "
            "hífen e sublinhado. Gere um com: python3 -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    if public_url.startswith("https://") and not secret:
        raise SystemExit(
            "A ponte está configurada para a internet (PUBLIC_URL com https), mas PONTE_SEGREDO está vazio. "
            "Sem segredo, qualquer pessoa poderia usar a ponte e consumir o limite da sua assinatura. "
            "Defina PONTE_SEGREDO no .env antes de iniciar."
        )
    devices = frozenset(
        normalize_mac(item) for item in env("PLACAS_PERMITIDAS", "").replace(";", ",").split(",") if item.strip()
    )

    return Config(
        llm=llm,
        claude_model=env("PONTE_MODEL", "claude-opus-5-5").strip(),
        gemini_api_key=gemini_api_key,
        gemini_model=env("GEMINI_MODEL", "gemini-3.8-live").strip(),
        gemini_voice=env("GEMINI_VOICE", "Kore").strip(),
        gemini_search=env("GEMINI_BUSCA", "1").strip() in ("1", "true", "sim"),
        gemini_idle_s=int(env("GEMINI_INATIVIDADE_S", "120")),
        timezone=env("FUSO_HORARIO", "America/Sao_Paulo").strip(),
        default_city=env("CIDADE_PADRAO", "").strip(),
        robot_name=env("ROBO_NOME", "").strip(),
        claude_effort=cast(Effort, effort),
        public_url=public_url,
        port=port,
        secret=secret,
        allowed_devices=devices,
        whisper_model=env("WHISPER_MODEL", "large-v3-turbo").strip(),
        whisper_device=env("WHISPER_DEVICE", "auto").strip(),
        whisper_language=env("WHISPER_LANGUAGE", "pt").strip(),
        tts_engine=tts_engine,
        kokoro_voice=env("KOKORO_VOICE", "pf_dora").strip(),
        kokoro_speed=float(env("KOKORO_SPEED", "1.0")),
        piper_voice_path=ROOT / "vozes" / f"{voice}.onnx",
        silence_ms=int(env("SILENCE_MS", "700")),
        log_mic_levels=env("MIC_LEVELS", "0").strip() in ("1", "true", "sim"),
    )
