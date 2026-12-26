import os
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


class ServerSettings(BaseSettings):
    """Server configuration settings"""

    host: str = Field(
        default="127.0.0.1", env="IMPETUS_HOST"
    )  # Secure local-only binding
    port: int = Field(default=8080, env="IMPETUS_PORT")
    debug: bool = Field(default=False, env="IMPETUS_DEBUG")
    cors_origins: list[str] = Field(
        default=[
            "http://localhost:3000",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
        ],
        env="IMPETUS_CORS_ORIGINS",
    )
    api_key: str | None = Field(default=None, env="IMPETUS_API_KEY")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v):
        if v is None or v == "":
            return [
                "http://localhost:3000",
                "http://localhost:5173",
                "http://127.0.0.1:3000",
                "http://127.0.0.1:5173",
            ]
        if isinstance(v, str):
            origins = [origin.strip() for origin in v.split(",") if origin.strip()]
        elif isinstance(v, (list, tuple)):
            origins = [str(origin).strip() for origin in v if str(origin).strip()]
        else:
            raise ValueError("IMPETUS_CORS_ORIGINS must be a comma-separated string or list")
        if any(origin == "*" or origin.lower() == "null" for origin in origins):
            raise ValueError("Wildcard and null CORS origins are not allowed")
        origin_pattern = re.compile(r"^https?://[^/]+$")
        invalid = [origin for origin in origins if not origin_pattern.fullmatch(origin)]
        if invalid:
            raise ValueError(
                "CORS origins must be absolute http(s) origins without a path "
                f"(rejected: {', '.join(invalid)})"
            )
        if not origins:
            raise ValueError("IMPETUS_CORS_ORIGINS must include at least one origin")
        return origins

    # WebSocket settings
    websocket_ping_interval: int = Field(default=25, env="IMPETUS_WS_PING_INTERVAL")
    websocket_ping_timeout: int = Field(default=60, env="IMPETUS_WS_PING_TIMEOUT")

    model_config = SettingsConfigDict(env_prefix="IMPETUS_")


class ModelSettings(BaseSettings):
    """Model configuration settings"""

    models_dir: Path = Field(
        default=Path.home() / ".impetus" / "models", env="IMPETUS_MODELS_DIR"
    )
    cache_dir: Path = Field(
        default=Path.home() / ".impetus" / "cache", env="IMPETUS_CACHE_DIR"
    )
    max_loaded_models: int = Field(default=3, env="IMPETUS_MAX_LOADED_MODELS")
    default_model: str = Field(
        default="mlx-community/Mistral-7B-Instruct-v0.3-4bit",
        env="IMPETUS_DEFAULT_MODEL",
    )

    # Model loading settings
    load_in_4bit: bool = Field(default=True, env="IMPETUS_LOAD_IN_4BIT")
    max_memory_gb: float | None = Field(default=None, env="IMPETUS_MAX_MEMORY_GB")
    require_model_for_ready: bool = Field(
        default=False, env="IMPETUS_REQUIRE_MODEL_FOR_READY"
    )

    @field_validator("models_dir", "cache_dir", mode="before")
    @classmethod
    def create_directories(cls, v):
        path = Path(v)
        path.mkdir(parents=True, exist_ok=True)
        return path

    model_config = SettingsConfigDict(env_prefix="IMPETUS_")


class InferenceSettings(BaseSettings):
    """Inference configuration settings"""

    max_tokens: int = Field(default=2048, env="IMPETUS_MAX_TOKENS")
    temperature: float = Field(default=0.7, env="IMPETUS_TEMPERATURE")
    top_p: float = Field(default=0.95, env="IMPETUS_TOP_P")
    repetition_penalty: float = Field(default=1.0, env="IMPETUS_REPETITION_PENALTY")

    # Batch settings
    max_batch_size: int = Field(default=1, env="IMPETUS_MAX_BATCH_SIZE")

    # Performance settings
    use_cache: bool = Field(default=True, env="IMPETUS_USE_CACHE")
    stream_by_default: bool = Field(default=True, env="IMPETUS_STREAM_BY_DEFAULT")

    model_config = SettingsConfigDict(env_prefix="IMPETUS_")


class HardwareSettings(BaseSettings):
    """Hardware optimization settings"""

    performance_mode: Literal["efficiency", "balanced", "performance"] = Field(
        default="balanced", env="IMPETUS_PERFORMANCE_MODE"
    )
    enable_thermal_management: bool = Field(
        default=True, env="IMPETUS_ENABLE_THERMAL_MANAGEMENT"
    )
    enable_neural_engine: bool = Field(default=True, env="IMPETUS_ENABLE_NEURAL_ENGINE")
    enable_metal: bool = Field(default=True, env="IMPETUS_ENABLE_METAL")

    # Resource limits
    max_cpu_percent: float = Field(default=80.0, env="IMPETUS_MAX_CPU_PERCENT")
    max_memory_percent: float = Field(default=75.0, env="IMPETUS_MAX_MEMORY_PERCENT")

    model_config = SettingsConfigDict(env_prefix="IMPETUS_")


class ComputeSettings(BaseSettings):
    """Compute routing configuration for hybrid ANE/GPU inference"""

    enable_ane: bool = Field(default=True, env="IMPETUS_ENABLE_ANE")
    enable_metal: bool = Field(default=True, env="IMPETUS_ENABLE_METAL")
    preferred_embedding_device: Literal["auto", "ane", "gpu", "cpu"] = Field(
        default="auto", env="IMPETUS_PREFERRED_EMBEDDING_DEVICE"
    )
    default_embedding_model: str = Field(
        default="all-MiniLM-L6-v2", env="IMPETUS_DEFAULT_EMBEDDING_MODEL"
    )
    ane_max_model_size_mb: int = Field(default=500, env="IMPETUS_ANE_MAX_MODEL_SIZE_MB")
    ane_quantization: Literal["float16", "int8", "palettized"] = Field(
        default="float16", env="IMPETUS_ANE_QUANTIZATION"
    )
    embedding_cache_dir: Path = Field(
        default=Path.home() / ".impetus" / "models" / "embeddings",
        env="IMPETUS_EMBEDDING_CACHE_DIR",
    )
    max_batch_size_embedding: int = Field(
        default=32, env="IMPETUS_MAX_BATCH_SIZE_EMBEDDING"
    )

    @field_validator("embedding_cache_dir", mode="before")
    @classmethod
    def create_embedding_cache_dir(cls, v):
        path = Path(v)
        path.mkdir(parents=True, exist_ok=True)
        return path

    model_config = SettingsConfigDict(env_prefix="IMPETUS_")


class VectorStoreSettings(BaseSettings):
    """Vector store configuration for RAG pipeline"""

    enabled: bool = Field(default=True, env="IMPETUS_VECTORSTORE_ENABLED")
    persist_directory: Path = Field(
        default=Path.home() / ".impetus" / "vectorstore", env="IMPETUS_VECTORSTORE_DIR"
    )
    default_collection: str = Field(
        default="documents", env="IMPETUS_VECTORSTORE_DEFAULT_COLLECTION"
    )
    embedding_model: str = Field(
        default="all-MiniLM-L6-v2", env="IMPETUS_VECTORSTORE_EMBEDDING_MODEL"
    )
    chunk_size: int = Field(default=512, env="IMPETUS_CHUNK_SIZE")
    chunk_overlap: int = Field(default=50, env="IMPETUS_CHUNK_OVERLAP")
    max_results: int = Field(default=5, env="IMPETUS_VECTORSTORE_MAX_RESULTS")

    @field_validator("persist_directory", mode="before")
    @classmethod
    def create_persist_directory(cls, v):
        path = Path(v)
        path.mkdir(parents=True, exist_ok=True)
        return path

    model_config = SettingsConfigDict(env_prefix="IMPETUS_")


class Settings(BaseSettings):
    """Main application settings"""

    app_name: str = "Impetus LLM Server"
    version: str = "0.1.0"

    # Sub-settings
    server: ServerSettings = Field(default_factory=ServerSettings)
    model: ModelSettings = Field(default_factory=ModelSettings)
    inference: InferenceSettings = Field(default_factory=InferenceSettings)
    hardware: HardwareSettings = Field(default_factory=HardwareSettings)
    compute: ComputeSettings = Field(default_factory=ComputeSettings)
    vectorstore: VectorStoreSettings = Field(default_factory=VectorStoreSettings)

    # Logging
    log_level: str = Field(default="INFO", env="IMPETUS_LOG_LEVEL")
    log_file: Path | None = Field(default=None, env="IMPETUS_LOG_FILE")

    # Environment
    environment: Literal["development", "production", "testing"] = Field(
        default="development", env="IMPETUS_ENV"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Skip dotenv when `.env` exists but is unreadable.

        pydantic-settings opens ``env_file`` even when the same keys are
        already in the process environment. A host-owned mode-600 bind
        mount is unreadable to the container's non-root user and raises
        ``PermissionError`` at import time.
        """
        dotenv = Path(".env")
        try:
            readable = dotenv.is_file() and os.access(dotenv, os.R_OK)
        except OSError:
            readable = False
        if readable:
            return init_settings, env_settings, dotenv_settings, file_secret_settings
        return init_settings, env_settings, file_secret_settings


# Singleton settings instance
settings = Settings()
