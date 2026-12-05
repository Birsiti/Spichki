"""The daily digest links to the configured entry point for the application."""
from unittest.mock import patch

from bot import secretary

url = "https://example.invalid/app"
with patch.object(secretary, "DAILY_APP_BUTTON_URL", url):
    for heading in ("Такси РБ · итог дня, 15.10", ""):
        buttons = secretary.digest_markup(heading)["inline_keyboard"]
        assert buttons[0][0]["url"] == url

print("Daily digest app button OK")
