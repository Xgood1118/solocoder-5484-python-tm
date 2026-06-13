import os
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    port: int = int(os.getenv("PORT", "8000"))
    backup_dir: str = "data"
    backup_interval_minutes: int = 30
    avg_translation_seconds: int = 90
    sequence_matcher_threshold: float = 0.85
    jaccard_threshold: float = 0.7

    class Config:
        env_file = ".env"


settings = Settings()

VALID_DOMAINS = ["法律", "技术", "产品", "营销", "通用"]
ISO_639_1_CODES = ["zh", "en", "ja", "ko", "fr", "de", "es", "ru", "ar"]
