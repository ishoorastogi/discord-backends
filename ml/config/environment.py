"""Load local ML service environment configuration."""

from pathlib import Path

from dotenv import load_dotenv


_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def load_environment(path: Path | None = None) -> bool:
    """Load the ML .env file without replacing process environment values."""
    return load_dotenv(dotenv_path=path or _ENV_FILE, override=False)
