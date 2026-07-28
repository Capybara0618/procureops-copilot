from __future__ import annotations

from collections import OrderedDict
import contextlib
import hashlib
import io
import logging
import math
import re
from pathlib import Path


ASCII_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+")
CJK_CHAR_PATTERN = re.compile(r"[\u4e00-\u9fff]")


def tokenize_text(text: str) -> list[str]:
    lowered = text.lower()
    tokens = [token.lower() for token in ASCII_TOKEN_PATTERN.findall(lowered)]
    chars = CJK_CHAR_PATTERN.findall(text)
    tokens.extend(chars)
    tokens.extend("".join(chars[index : index + 2]) for index in range(len(chars) - 1))
    return tokens


class EmbeddingService:
    ALLOWED_BACKENDS = {"auto", "sentence_transformer", "stable_hash"}
    BGE_ZH_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："
    ENCODING_CONTRACT_VERSION = "query_passage_v2"

    def __init__(
        self,
        *,
        backend: str = "auto",
        model_name: str = "",
        model_revision: str = "",
        device: str = "cpu",
        fallback_dimensions: int = 48,
    ) -> None:
        normalized_backend = (backend or "auto").strip().lower()
        if normalized_backend not in self.ALLOWED_BACKENDS:
            raise ValueError(f"Unsupported embedding backend: {backend}")
        self.backend = normalized_backend
        self.model_name = model_name.strip()
        self.model_revision = model_revision.strip()
        self.device = device
        self.fallback_dimensions = fallback_dimensions
        self.dimensions = fallback_dimensions
        self._model = None
        self._load_error = ""
        self._using_sentence_transformer = False
        self.cache_max_entries = 256
        self._embedding_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._cache_hits = 0
        self._cache_misses = 0

    def embed_query(self, text: str) -> list[float]:
        """Encode a retrieval query using the model's documented query contract."""
        normalized = text or ""
        if "bge" in self.model_name.lower() and "zh" in self.model_name.lower():
            normalized = f"{self.BGE_ZH_QUERY_INSTRUCTION}{normalized}"
        return self._embed(normalized, cache_namespace="query")

    def embed_passage(self, text: str) -> list[float]:
        """Encode an indexed passage without applying a query-only instruction."""
        return self._embed(text or "", cache_namespace="passage")

    def embed_text(self, text: str) -> list[float]:
        """Backward-compatible alias for passage encoding."""
        return self.embed_passage(text)

    def _embed(self, text: str, *, cache_namespace: str) -> list[float]:
        cache_key = self._build_cache_key(text, cache_namespace=cache_namespace)
        cached = self._embedding_cache.get(cache_key)
        if cached is not None:
            self._embedding_cache.move_to_end(cache_key)
            self._cache_hits += 1
            return list(cached)
        self._cache_misses += 1

        model = self._load_model()
        if model is not None:
            vector = model.encode(
                [text or ""],
                normalize_embeddings=True,
                show_progress_bar=False,
                convert_to_numpy=True,
            )[0]
            values = [float(item) for item in vector.tolist()]
            self.dimensions = len(values)
            self._store_cache(cache_key, values)
            return values

        if self.backend == "sentence_transformer":
            reason = self._load_error or "sentence-transformer model is unavailable"
            raise RuntimeError(f"Required embedding backend is unavailable: {reason}")

        vector = [0.0] * self.fallback_dimensions
        tokens = tokenize_text(text)
        if not tokens:
            self._store_cache(cache_key, vector)
            return vector

        for token in tokens:
            # Python's built-in hash is intentionally randomized per process.
            # Using it here makes persisted fallback vectors incompatible with
            # query vectors produced after an application restart.
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest, byteorder="big", signed=False) % self.fallback_dimensions
            vector[index] += 1.0

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            self._store_cache(cache_key, vector)
            return vector
        normalized = [value / norm for value in vector]
        self._store_cache(cache_key, normalized)
        return normalized

    def _load_model(self):
        if self._model is not None:
            return self._model
        if self.backend == "stable_hash":
            return None
        if not self.model_name:
            self._load_error = "embedding model name is empty"
            return None

        model_path = Path(self.model_name)
        if model_path.is_absolute() and not model_path.exists():
            self._load_error = f"embedding model path not found: {self.model_name}"
            return None

        try:
            from sentence_transformers import SentenceTransformer  # type: ignore
            from transformers.utils import logging as hf_logging  # type: ignore

            hf_logging.set_verbosity_error()
            logging.getLogger("transformers.utils.loading_report").setLevel(logging.ERROR)

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                model_kwargs: dict[str, str] = {"device": self.device}
                if self.model_revision:
                    model_kwargs["revision"] = self.model_revision
                self._model = SentenceTransformer(self.model_name, **model_kwargs)
            get_dimension = getattr(self._model, "get_embedding_dimension", None) or getattr(
                self._model,
                "get_sentence_embedding_dimension",
            )
            self.dimensions = int(get_dimension() or self.fallback_dimensions)
            self._using_sentence_transformer = True
            return self._model
        except Exception as exc:  # pragma: no cover - fallback path
            self._load_error = str(exc)
            self._model = None
            self._using_sentence_transformer = False
            return None

    @property
    def using_sentence_transformer(self) -> bool:
        return self._using_sentence_transformer

    @property
    def load_error(self) -> str:
        return self._load_error

    def ensure_ready(self) -> None:
        if self.backend != "sentence_transformer":
            return
        if self._load_model() is None:
            reason = self._load_error or "unknown model loading error"
            raise RuntimeError(f"Sentence-transformer embedding startup check failed: {reason}")

    def runtime_info(self) -> dict[str, object]:
        active_backend = "sentence_transformer" if self._using_sentence_transformer else "stable_hash"
        return {
            "requested_backend": self.backend,
            "active_backend": active_backend,
            "ready": self.backend != "sentence_transformer" or self._using_sentence_transformer,
            "model": self.model_name if self._using_sentence_transformer else "stable-hash-v1",
            "requested_model": self.model_name,
            "model_revision": self.model_revision,
            "dimensions": self.dimensions,
            "encoding_contract_version": self.ENCODING_CONTRACT_VERSION,
            "query_instruction": (
                self.BGE_ZH_QUERY_INSTRUCTION
                if "bge" in self.model_name.lower() and "zh" in self.model_name.lower()
                else ""
            ),
            "load_error": self._load_error,
        }

    def cache_stats(self) -> dict[str, int]:
        return {
            "size": len(self._embedding_cache),
            "hits": self._cache_hits,
            "misses": self._cache_misses,
        }

    def _build_cache_key(self, text: str, *, cache_namespace: str) -> str:
        raw = (
            f"{self.model_name}|{self.model_revision}|{self.device}|"
            f"{cache_namespace}|{text or ''}"
        )
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def _store_cache(self, cache_key: str, values: list[float]) -> None:
        self._embedding_cache[cache_key] = list(values)
        self._embedding_cache.move_to_end(cache_key)
        while len(self._embedding_cache) > self.cache_max_entries:
            self._embedding_cache.popitem(last=False)

    @staticmethod
    def cosine_similarity(a: list[float], b: list[float]) -> float:
        if not a or not b:
            return 0.0
        return sum(x * y for x, y in zip(a, b))
