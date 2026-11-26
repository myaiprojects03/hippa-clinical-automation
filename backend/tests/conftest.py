"""Session-wide setup for live tests: init DB once, delete seeded Trello cards at the end."""

import pytest

from app.db.init_db import init_db
from app.db.session import engine
from tests.helpers import created_cards, trello


@pytest.fixture(scope="session", autouse=True)
async def _live_setup_and_cleanup():
    await init_db(engine)
    yield
    for card_id in created_cards:
        try:
            await trello.delete_card(card_id)
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
