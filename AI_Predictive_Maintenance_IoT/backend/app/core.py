from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = "sqlite:///./maintenance.db"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    model_dir: str = "models"
    llm_timeout_seconds: float = 90
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
