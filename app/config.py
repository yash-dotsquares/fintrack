from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="./.env", extra="ignore")
    db_host: str = "localhost"
    db_port: int = 3306
    db_name: str = "fintrack"

    mysql_user: str
    mysql_password: str

    @property
    def database_url(self) -> str:
        password = quote_plus(self.mysql_password)
        return (
            f"mysql+aiomysql://{self.mysql_user}:"
            f"{password}@{self.db_host}:"
            f"{self.db_port}/{self.db_name}"
        )


settings = Settings()
