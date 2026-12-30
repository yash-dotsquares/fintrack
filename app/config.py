from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="./.env", extra="ignore")
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "fintrack"
    
    groq_api_key: str
    groq_model: str = 'openai/gpt-oss-20b'
    mysql_user: str
    mysql_password: str

    @property
    def database_url(self) -> str:
        password = quote_plus(self.mysql_password)
        return (
            f"mysql+aiomysql://{self.mysql_user}:"
            f"{password}@{self.mysql_host}:"
            f"{self.mysql_port}/{self.mysql_database}"
        )


settings = Settings()
