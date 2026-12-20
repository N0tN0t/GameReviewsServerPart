import hashlib
import re
from typing import Any
from uuid import UUID

URL_PATTERN = re.compile(r"(https?://|www\.)\S+", re.IGNORECASE)
STOP_WORDS = {"казино", "ставки", "промокод", "бесплатные деньги", "купить аккаунт"}
MIN_NORMALIZED_LENGTH = 20


class SimpleTextModerationFilter:
    def __init__(self, review_repo: Any | None = None) -> None:
        self._review_repo = review_repo

    @staticmethod
    def normalize_text(text: str) -> str:
        return " ".join(text.split())

    @staticmethod
    def compute_hash(text: str) -> str:
        normalized = " ".join(text.lower().split())
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    async def check_text(
        self,
        user_id: UUID,
        text: str,
        exclude_review_id: UUID | None = None,
    ) -> tuple[bool, str, str]:
        normalized = self.normalize_text(text)
        content_hash = self.compute_hash(normalized)
        lowered = normalized.lower()

        if len(normalized) < MIN_NORMALIZED_LENGTH:
            return False, "text_too_short", content_hash

        if URL_PATTERN.search(normalized):
            return False, "url_spam_detected", content_hash

        for word in STOP_WORDS:
            if word in lowered:
                return False, f"stop_word:{word}", content_hash

        if self._review_repo is not None:
            is_dup = await self._review_repo.has_duplicate_hash_recent(
                content_hash, exclude_review_id=exclude_review_id
            )
            if is_dup:
                return False, "duplicate_text_24h", content_hash

        return True, "passed_all_checks", content_hash
