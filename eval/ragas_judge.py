"""
Optional Ragas scoring (Faithfulness + AnswerRelevancy) with Gemini as judge/embedder.

Ragas is imported lazily so the rest of the project (and CI) works without it:
    pip install -r requirements-dev.txt

The metric objects are injected, so the data flow is unit-tested with fakes;
the actual scoring needs a real GEMINI_API_KEY.

Note: the judge is the same model family as the generator (Gemini), which can
bias scores in the model's favour. The README reports both judges side by side.
"""

import asyncio
from typing import Any, Optional

EMBEDDING_MODEL = "gemini-embedding-001"


class RagasJudge:
    def __init__(self, faithfulness: Any, relevancy: Any) -> None:
        self._faithfulness = faithfulness
        self._relevancy = relevancy
        # One persistent loop: async Gemini clients break if each call uses a new loop.
        self._loop = asyncio.new_event_loop()

    @classmethod
    def from_settings(cls, api_key: Optional[str] = None) -> "RagasJudge":
        try:
            from google import genai
            from ragas.embeddings import GoogleEmbeddings
            from ragas.llms import llm_factory
            from ragas.metrics.collections import AnswerRelevancy, Faithfulness
        except ImportError as e:  # pragma: no cover - depends on optional install
            raise RuntimeError("Ragas is not installed. Run: pip install -r requirements-dev.txt") from e

        from src.core.config import get_settings

        settings = get_settings()
        key = api_key or settings.effective_llm_key
        if not key:
            raise RuntimeError("GEMINI_API_KEY is required for the Ragas judge")
        client = genai.Client(api_key=key)
        llm = llm_factory(settings.gemini_model, provider="google", client=client)
        # Instantiated directly: the generic embedding_factory does not pass the
        # client through and falls back to (missing) application-default credentials.
        embeddings = GoogleEmbeddings(client=client, model=EMBEDDING_MODEL)
        return cls(Faithfulness(llm=llm), AnswerRelevancy(llm=llm, embeddings=embeddings))

    def score(self, question: str, response: str, contexts: list[str]) -> dict:
        """Returns {"faithfulness": float, "answer_relevancy": float} (a key is replaced by
        "<name>_error" when that metric fails, so one failure never loses the run)."""
        return self._loop.run_until_complete(self._score(question, response, contexts))

    async def _score(self, question: str, response: str, contexts: list[str]) -> dict:
        out: dict = {}
        try:
            r = await self._faithfulness.ascore(
                user_input=question, response=response, retrieved_contexts=contexts
            )
            out["faithfulness"] = float(r.value)
        except Exception as e:
            out["faithfulness_error"] = f"{type(e).__name__}: {e}"
        try:
            r = await self._relevancy.ascore(user_input=question, response=response)
            out["answer_relevancy"] = float(r.value)
        except Exception as e:
            out["answer_relevancy_error"] = f"{type(e).__name__}: {e}"
        return out

    def close(self) -> None:
        self._loop.close()
