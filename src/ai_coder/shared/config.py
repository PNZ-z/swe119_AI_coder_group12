# Peining Zhang, peiniz1@uci.edu
"""Minimal local configuration for demo, MCP smoke, and live development."""

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, SecretStr

from ai_coder.shared.schemas import Schema


class Settings(Schema):
    """Keep model keys out of serialized task data and logs."""

    mode: Literal["demo", "mcp", "live"] = "demo"
    artifacts_dir: Path = Path("artifacts")
    generation_url: str = "http://127.0.0.1:8001/mcp"
    testing_url: str = "http://127.0.0.1:8002/mcp"
    timeout_seconds: float = Field(default=60, gt=0)
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = ""

    @classmethod
    def from_env(cls):
        """Load local .env while preserving explicitly exported environment values."""
        load_dotenv()
        return cls(
            mode=os.getenv("AI_CODER_MODE", "demo"),
            artifacts_dir=Path(os.getenv("ARTIFACTS_DIR", "artifacts")),
            generation_url=os.getenv("GENERATION_MCP_URL", "http://127.0.0.1:8001/mcp"),
            testing_url=os.getenv("TESTING_MCP_URL", "http://127.0.0.1:8002/mcp"),
            timeout_seconds=float(os.getenv("TOOL_TIMEOUT_SECONDS", "60")),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_model=os.getenv("GEMINI_MODEL", ""),
        )
