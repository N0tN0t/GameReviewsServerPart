from uuid import UUID, uuid4

import pytest

from src.infrastructure.moderation.text_filter import SimpleTextModerationFilter


class FakeDupRepo:
    def __init__(self, existing_id: UUID, existing_hash: str) -> None:
        self.existing_id = existing_id
        self.existing_hash = existing_hash

    async def has_duplicate_hash_recent(
        self, content_hash: str, exclude_review_id: UUID | None = None
    ) -> bool:
        if content_hash != self.existing_hash:
            return False
        return exclude_review_id != self.existing_id


@pytest.mark.asyncio
async def test_moderation_filter_blocks_links_and_stopwords():
    flt = SimpleTextModerationFilter()
    ok_link, rule_link, _ = await flt.check_text(
        uuid4(), "Отличная игра, заходи на https://spam.test"
    )
    ok_word, rule_word, _ = await flt.check_text(uuid4(), "Лучший промокод только у нас в профиле")
    ok_good, rule_good, _ = await flt.check_text(
        uuid4(), "Отличный сюжет и плавная боевая система."
    )

    assert not ok_link and rule_link == "url_spam_detected"
    assert not ok_word and rule_word.startswith("stop_word:")
    assert ok_good and rule_good == "passed_all_checks"


@pytest.mark.asyncio
async def test_moderation_filter_checks_normalized_min_length():
    flt = SimpleTextModerationFilter()
    padded_short = "a" + (" " * 30) + "b"
    ok, rule, _ = await flt.check_text(uuid4(), padded_short)
    assert not ok and rule == "text_too_short"


@pytest.mark.asyncio
async def test_moderation_filter_excludes_self_duplicate():
    text = "Хорошая боевая система и достойный сюжет."
    own_id = uuid4()
    other_id = uuid4()
    content_hash = SimpleTextModerationFilter.compute_hash(text)
    flt = SimpleTextModerationFilter(FakeDupRepo(own_id, content_hash))

    ok_self, rule_self, _ = await flt.check_text(uuid4(), text, exclude_review_id=own_id)
    ok_other, rule_other, _ = await flt.check_text(uuid4(), text, exclude_review_id=other_id)

    assert ok_self and rule_self == "passed_all_checks"
    assert not ok_other and rule_other == "duplicate_text_24h"
