import os
import sys
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from tokentrack.app import LOGIN_WAITING, Card, wait_text
from tokentrack.providers import (
    CredentialsExpired,
    Limit,
    NotConfigured,
    Provider,
    ProviderError,
    Usage,
)


class FakeProvider(Provider):
    name = "Fake"
    login_label = "登入"

    def __init__(self, code: str = ""):
        self.code = code
        self.logged_in = False
        self.fetches = 0

    def login_command(self):
        return [sys.executable, "-c", self.code]

    def fetch(self):
        self.fetches += 1
        if not self.logged_in:
            raise ProviderError("未登入")
        return Usage("Plus", [Limit("每週", 10)])


class CardTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "逾時")
            self.app.processEvents()
            time.sleep(0.01)


class ManualRefreshTests(CardTestCase):
    def loaded_card(self):
        provider = FakeProvider()
        provider.logged_in = True
        card = Card(provider)
        card.refresh()
        self.wait(lambda: card.usage is not None)
        return card, provider

    def test_shows_progress_then_time(self):
        card, provider = self.loaded_card()
        card.last_attempt -= 60
        card.refresh(manual=True)
        self.assertEqual(card.status.text(), "更新中…")
        self.wait(lambda: not card.busy)
        self.assertTrue(card.status.text().startswith("更新於"))
        self.assertEqual(provider.fetches, 2)

    def test_too_soon_explains_and_restores(self):
        card, provider = self.loaded_card()
        before = card.status.text()
        card.refresh(manual=True)
        self.assertIn("秒後可再更新", card.status.text())
        self.assertEqual(provider.fetches, 1)
        card.notice_timer.start(0)
        self.wait(lambda: card.status.text() == before)

    def test_rate_limited_explains(self):
        class Limited(FakeProvider):
            def fetch(self):
                raise ProviderError("限流", retry_after=600)

        card = Card(Limited())
        card.refresh()
        self.wait(lambda: card.failures == 1)
        card.refresh(manual=True)
        self.assertIn("伺服器限流中，10 分鐘", card.status.text())

    def test_wait_text(self):
        self.assertEqual([wait_text(x) for x in (0.2, 59, 61)], ["1 秒", "59 秒", "2 分鐘"])


class LoginTests(CardTestCase):
    def test_success_refreshes_despite_backoff(self):
        provider = FakeProvider("pass")
        card = Card(provider)
        card.refresh()
        self.wait(lambda: card.failures == 1)
        provider.logged_in = True
        card.login()
        self.assertEqual(card.status.text(), LOGIN_WAITING)
        self.wait(lambda: card.usage is not None)
        self.assertIsNone(card.login_process)

    def test_success_during_running_fetch_queries_again(self):
        release = threading.Event()

        class Slow(FakeProvider):
            def fetch(self):
                logged_in = self.logged_in
                if not logged_in:
                    release.wait(10)
                    self.fetches += 1
                    raise ProviderError("未登入")
                return super().fetch()

        provider = Slow("pass")
        card = Card(provider)
        card.refresh()
        time.sleep(0.1)
        provider.logged_in = True
        card.login()
        self.wait(lambda: card.refresh_again)
        release.set()
        self.wait(lambda: card.usage is not None)
        self.assertEqual(provider.fetches, 2)

    def test_expired_recovers_on_next_tick(self):
        class Expired(FakeProvider):
            def fetch(self):
                if not self.logged_in:
                    self.fetches += 1
                    raise CredentialsExpired("過期")
                return super().fetch()

        provider = Expired()
        card = Card(provider)
        for count in (1, 2, 3):
            card.refresh()
            self.wait(lambda: provider.fetches == count and not card.busy)
        self.assertEqual(card.status.text(), "過期")
        provider.logged_in = True
        card.refresh()
        self.wait(lambda: card.usage is not None)
        self.assertRegex(card.status.text(), r"^更新於 \d\d:\d\d:\d\d$")

    def test_failure(self):
        card = Card(FakeProvider("raise SystemExit(1)"))
        card.login()
        self.wait(lambda: card.login_process is None)
        self.assertIn("登入未完成", card.status.text())

    def test_second_click_replaces_first_and_cancel_stops(self):
        card = Card(FakeProvider("import time; time.sleep(60)"))
        card.login()
        first = card.login_process
        card.login()
        second = card.login_process
        self.assertIsNot(first, second)
        first.wait(5)
        self.app.processEvents()
        self.assertIs(card.login_process, second)
        card.cancel_login()
        second.wait(5)

    def test_not_installed(self):
        class Missing(FakeProvider):
            def login_command(self):
                raise NotConfigured("尚未安裝")

        card = Card(Missing())
        card.login()
        self.assertEqual(card.status.text(), "尚未安裝")


if __name__ == "__main__":
    unittest.main()
