from __future__ import annotations
import os
from dotenv import load_dotenv

from src.config.llm_providers import get_provider

load_dotenv(override=True)

class Settings:
    """
    A centralized class to hold all application settings loaded from environment variables.
    """
    def __init__(self):
        # Base folder holding one working directory per job: temp/jobs/{job_id}/
        self.JOBS_BASE_PATH: str = "./temp/jobs"
        # Finished deliverables land here, one folder per job. Kept separate
        # from JOBS_BASE_PATH so clearing scratch never deletes output.
        self.RESULTS_BASE_PATH: str = "./results"
        self.MAX_UPLOAD_SIZE_MB: int = 400

        # --- LLM provider selection ---
        # Which provider BaseAgent builds its chat client from: "openai" |
        # "groq" | "gemini" (src/config/llm_providers.py has the full list).
        # Only this provider's API key is required — the others stay optional
        # so switching providers never means juggling unused keys.
        self.LLM_PROVIDER: str = self._get_optional("LLM_PROVIDER", "gemini").strip().lower()
        provider = get_provider(self.LLM_PROVIDER)

        self.LLM_API_KEY: str = self._get_required(provider.api_key_env)
        self.MODEL_SMALL: str = self._get_optional(
            "MODEL_SMALL", provider.default_models["small"]
        )
        self.MODEL_MEDIUM: str = self._get_optional(
            "MODEL_MEDIUM", provider.default_models["medium"]
        )
        self.MODEL_LARGE: str = self._get_optional(
            "MODEL_LARGE", provider.default_models["large"]
        )

        self.MAX_RETRIES: int = 3
        self.LLM_TEMPERATURE: float = -1

        # How many times the Verifier may bounce one section back to its writer
        # before it is flagged for human review instead (CLAUDE.md §6.6).
        self.MAX_SECTION_RETRIES: int = 2

        # LangGraph superstep ceiling. Per-section retry loops add supersteps,
        # so the LangGraph default of 25 is too tight for a full 14-section run.
        self.GRAPH_RECURSION_LIMIT: int = 100

        # --- LangSmith tracing (opt-in) ---
        # When LANGSMITH_API_KEY is set, LangChain/LangGraph auto-trace runs.
        # Left empty -> tracing simply off; never blocks a run.
        self.LANGSMITH_API_KEY: str | None = self._get_optional("LANGSMITH_API_KEY")
        self.LANGSMITH_PROJECT: str = self._get_optional(
            "LANGSMITH_PROJECT", "ai-code-documentation"
        )

        # --- CodeUnderstandingAgent knobs ---
        # Large files are truncated before being sent to the LLM (chars).
        self.MAX_FILE_CHARS: int = 16000
        # How many per-file summary LLM calls run concurrently.
        self.SUMMARY_CONCURRENCY: int = 8

    @staticmethod
    def _get_required(key: str) -> str:
        """Get a required environment variable or raise ValueError."""
        value = os.getenv(key)
        if not value:
            raise ValueError(f"{key} not found in environment variables. Please check your .env file.")
        return value

    @staticmethod
    def _get_optional(key: str, default: str | None = None) -> str | None:
        """Get an optional environment variable, falling back to a default."""
        value = os.getenv(key)
        return value if value else default


    def enable_langsmith(self) -> bool:
        """
        Turn on LangSmith tracing if an API key is configured.

        LangChain/LangGraph read these env vars automatically, so setting them
        is all that's needed. Returns True if tracing was enabled.
        """
        if not self.LANGSMITH_API_KEY:
            return False
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_API_KEY"] = self.LANGSMITH_API_KEY
        os.environ["LANGSMITH_PROJECT"] = self.LANGSMITH_PROJECT
        return True


# Create a single instance of the settings to be imported across the application
settings = Settings()
settings.enable_langsmith()
