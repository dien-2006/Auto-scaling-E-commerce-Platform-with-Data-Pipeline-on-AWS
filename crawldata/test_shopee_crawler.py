import logging
import os
import unittest
from pathlib import Path
from unittest.mock import patch

logging.basicConfig(handlers=[logging.NullHandler()])

import shopee_crawler
from selenium.common.exceptions import WebDriverException


class CrawlerPathTests(unittest.TestCase):
    def test_paths_are_relative_to_the_crawler_script(self):
        script_dir = Path(shopee_crawler.__file__).resolve().parent

        self.assertEqual(shopee_crawler.BASE_DIR, script_dir)
        self.assertEqual(
            shopee_crawler.INPUT_FILE,
            script_dir / "master_data_crawled.xlsx",
        )
        self.assertEqual(
            shopee_crawler.BROWSER_PROFILE_DIR,
            Path(os.environ["LOCALAPPDATA"])
            / "ShopeeCrawler"
            / "ChromeProfile",
        )


class CaptchaPollingTests(unittest.TestCase):
    @patch.object(shopee_crawler, "MANUAL_CAPTCHA_TIMEOUT", 1)
    def test_missing_page_source_stops_polling_without_parsing_error(self):
        class Browser:
            page_source = None

        result = shopee_crawler.wait_for_manual_captcha(
            Browser(), "https://shopee.vn/product/1/2"
        )

        self.assertFalse(result)

    @patch.object(shopee_crawler, "MANUAL_CAPTCHA_TIMEOUT", 1)
    def test_closed_browser_session_stops_polling(self):
        class Browser:
            @property
            def page_source(self):
                raise WebDriverException("session is closed")

        result = shopee_crawler.wait_for_manual_captcha(
            Browser(), "https://shopee.vn/product/1/2"
        )

        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()
