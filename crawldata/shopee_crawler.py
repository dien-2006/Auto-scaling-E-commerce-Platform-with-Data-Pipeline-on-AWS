import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import TimeoutException, WebDriverException

# Windows PowerShell/cmd đôi khi dùng cp1252, không in được tiếng Việt.
# Đổi console sang UTF-8 để crawler không dừng ngay khi hiển thị hướng dẫn CAPTCHA.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
LOCAL_APP_DATA = os.environ.get("LOCALAPPDATA")
if not LOCAL_APP_DATA:
    raise RuntimeError("Biến môi trường LOCALAPPDATA chưa được cấu hình.")
BROWSER_PROFILE_DIR = Path(LOCAL_APP_DATA) / "ShopeeCrawler" / "ChromeProfile"

INPUT_FILE = BASE_DIR / "master_data_crawled.xlsx"
SOURCE_SHEET = "Sheet1"
URL_SHEET = "DoiChieu"

OUTPUT_EXCEL = BASE_DIR / "shopee_results_350.xlsx"
OUTPUT_CSV = BASE_DIR / "shopee_results_350.csv"
LOG_FILE = BASE_DIR / "crawler.log"

MAX_PRODUCTS = 350

# Login: Chrome mở Shopee, đợi phát hiện dấu hiệu đăng nhập.
LOGIN_URL = "https://shopee.vn/"
LOGIN_TIMEOUT = 300               # 5 phút
LOGIN_CHECK_INTERVAL = 2          # kiểm tra mỗi 2 giây

# Tải trang và nhịp crawl
PAGE_TIMEOUT = 40
PAGE_LOAD_WAIT_MIN = 4
PAGE_LOAD_WAIT_MAX = 8

MIN_DELAY = 15
MAX_DELAY = 30

BATCH_SIZE = 5
BATCH_BREAK_MIN = 90
BATCH_BREAK_MAX = 180

# CAPTCHA: lưu kết quả hiện có rồi dừng crawl.
STOP_ON_CHALLENGE = True
RESUME_EXISTING = True
MANUAL_CAPTCHA_TIMEOUT = 900

HEADLESS = False


# ============================================================
# 2. LOGGING
# ============================================================

BASE_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger("shopee_crawler")


# ============================================================
# 3. READ EXCEL AND PREPARE PRODUCT URLS
# ============================================================

def read_excel_data():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Không tìm thấy file Excel: {INPUT_FILE}"
        )

    logger.info("Đang đọc workbook: %s", INPUT_FILE)

    source_df = pd.read_excel(
        INPUT_FILE,
        sheet_name=SOURCE_SHEET,
        dtype=str
    )

    url_df = pd.read_excel(
        INPUT_FILE,
        sheet_name=URL_SHEET,
        dtype=str
    )

    source_df.columns = source_df.columns.astype(str).str.strip()
    url_df.columns = url_df.columns.astype(str).str.strip()

    required = ["product_id", "product_name", "description", "price"]
    missing = [col for col in required if col not in source_df.columns]

    if missing:
        raise ValueError(f"Sheet1 thiếu các cột: {missing}")

    if "product_id" not in url_df.columns:
        raise ValueError("Sheet DoiChieu thiếu cột product_id.")

    logger.info("Sheet1 có %d dòng.", len(source_df))
    logger.info("DoiChieu có %d dòng.", len(url_df))

    return source_df, url_df


def find_url_column(url_df):
    pattern = re.compile(
        r"https?://(?:www\.)?shopee\.vn/",
        re.IGNORECASE
    )

    for col in url_df.columns:
        values = url_df[col].dropna().astype(str)
        if values.map(lambda x: bool(pattern.search(x.strip()))).any():
            logger.info("Cột URL được phát hiện: %s", col)
            return col

    raise ValueError(
        "Không tìm thấy cột chứa URL shopee.vn trong sheet DoiChieu."
    )


def prepare_products():
    source_df, url_df = read_excel_data()
    url_column = find_url_column(url_df)

    # Workbook mới đặt shop_id trong product_id của Sheet1; ghép bằng
    # item_id trong image_key và URL, không ghép bằng shop_id bị trùng.
    if "image_key" in source_df.columns:
        source_df = source_df.copy()
        url_df = url_df.copy()
        source_df["_item_id"] = source_df["image_key"].str.extract(r"(\d+)_", expand=False)
        url_df["_item_id"] = url_df[url_column].str.extract(r"/product/\d+/(\d+)", expand=False)
        url_df["_item_id"] = url_df["_item_id"].fillna(
            url_df[url_column].str.extract(r"-i\.\d+\.(\d+)", expand=False))
        mapping = url_df.dropna(subset=["_item_id"]).drop_duplicates("_item_id")
        id_map = mapping.set_index("_item_id")["product_id"]
        mapped_ids = source_df["_item_id"].map(id_map)
        if "Tên trong file nguồn" in url_df.columns:
            names = url_df.dropna(subset=["Tên trong file nguồn"])
            names = names.drop_duplicates("Tên trong file nguồn", keep=False)
            mapped_ids = mapped_ids.fillna(source_df["product_name"].map(
                names.set_index("Tên trong file nguồn")["product_id"]))
        if mapped_ids.isna().any():
            raise ValueError("Có image_key không ghép được với link Shopee; dừng để tránh sai sản phẩm.")
        source_df["product_id"] = mapped_ids

    source_df = source_df[
        ["product_id", "product_name", "description", "price"]
    ].copy()

    source_df["product_id"] = (
        source_df["product_id"].fillna("").astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    )

    url_data = url_df[["product_id", url_column]].copy()
    url_data["product_id"] = (
        url_data["product_id"].fillna("").astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    )
    url_data = url_data.rename(columns={url_column: "product_url"})
    url_data["product_url"] = (
        url_data["product_url"].fillna("").astype(str).str.strip()
    )

    products = pd.merge(
        source_df,
        url_data,
        on="product_id",
        how="inner"
    )

    url_pattern = r"^https?://(?:www\.)?shopee\.vn/"
    products = products[
        products["product_url"].str.match(
            url_pattern,
            case=False,
            na=False
        )
    ].copy()

    products = products.drop_duplicates(
        subset=["product_id", "product_url"]
    )

    products = products.head(MAX_PRODUCTS).reset_index(drop=True)

    if products.empty:
        raise ValueError(
            "Không có sản phẩm nào ghép được product_id với URL Shopee."
        )

    logger.info("Có %d sản phẩm có URL hợp lệ.", len(products))
    return products


# ============================================================
# 4. CHROME DRIVER
# ============================================================

def create_driver():
    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    options = Options()
    options.add_argument("--start-maximized")
    options.add_argument("--lang=vi-VN")
    options.add_argument("--disable-notifications")
    options.add_argument(f"--user-data-dir={BROWSER_PROFILE_DIR}")
    options.add_argument("--profile-directory=Default")

    if HEADLESS:
        options.add_argument("--headless=new")

    # Selenium Manager tự xử lý ChromeDriver ở Selenium bản mới.
    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(PAGE_TIMEOUT)
    return driver


# ============================================================
# 5. LOGIN DETECTION
# ============================================================

def has_login_indicator(driver):
    """
    Nhận diện bằng dấu hiệu cookie/giao diện.
    Đây là heuristic, không phải xác thực chính thức từ Shopee.
    """

    try:
        cookies = driver.get_cookies()
        cookie_map = {
            c.get("name", "").lower(): c.get("value", "")
            for c in cookies
        }

        # Cookie SPC_U thường liên quan đến định danh người dùng.
        # Không in hoặc lưu giá trị cookie ra log.
        if cookie_map.get("spc_u"):
            return True

        if cookie_map.get("userid"):
            return True

        selectors = [
            "a[href*='/user/']",
            "[class*='navbar__username']",
            "[class*='username']"
        ]

        for selector in selectors:
            for element in driver.find_elements(By.CSS_SELECTOR, selector):
                try:
                    if element.is_displayed() and element.text.strip():
                        return True
                except WebDriverException:
                    continue

    except WebDriverException:
        return False

    return False


def wait_for_login(driver):
    logger.info("Mở Shopee để đăng nhập.")
    driver.get(LOGIN_URL)

    print("\n" + "=" * 60)
    print("ĐĂNG NHẬP SHOPEE")
    print("Hãy đăng nhập thủ công trên cửa sổ Chrome vừa mở.")
    print("Chương trình kiểm tra dấu hiệu đăng nhập mỗi 2 giây.")
    print(f"Thời gian chờ tối đa: {LOGIN_TIMEOUT // 60} phút.")
    print("=" * 60)

    deadline = time.monotonic() + LOGIN_TIMEOUT

    while time.monotonic() < deadline:
        if has_login_indicator(driver):
            logger.info("Đã phát hiện dấu hiệu phiên đăng nhập.")
            print("\nĐã phát hiện dấu hiệu đăng nhập. Bắt đầu chuẩn bị crawl.")
            time.sleep(3)
            return True

        remaining = max(0, int(deadline - time.monotonic()))
        print(
            f"\rĐang chờ đăng nhập... còn {remaining} giây ",
            end="",
            flush=True
        )
        time.sleep(LOGIN_CHECK_INTERVAL)

    print()
    logger.error(
        "Hết thời gian chờ. Không phát hiện được dấu hiệu đăng nhập."
    )
    return False


# ============================================================
# 6. DELAY HELPERS
# ============================================================

def random_delay(min_seconds, max_seconds, message):
    seconds = random.uniform(min_seconds, max_seconds)
    logger.info("%s: %.1f giây.", message, seconds)
    time.sleep(seconds)


# ============================================================
# 7. TEXT CLEANING
# ============================================================

def clean_text(value):
    if value is None or isinstance(value, (dict, list)):
        return None

    value = re.sub(r"\s+", " ", str(value)).strip()
    return value or None


# ============================================================
# 8. JSON-LD EXTRACTION
# ============================================================

def extract_json_ld(soup):
    result = {"price": None, "description": None}

    def process(data):
        if isinstance(data, list):
            for item in data:
                process(item)
            return

        if not isinstance(data, dict):
            return

        item_type = data.get("@type", "")
        if isinstance(item_type, list):
            item_type = " ".join(map(str, item_type))

        if "Product" in str(item_type):
            if not result["description"]:
                result["description"] = clean_text(data.get("description"))

            offers = data.get("offers", {})
            if isinstance(offers, list):
                offers = offers[0] if offers else {}

            if isinstance(offers, dict):
                price = offers.get("price")
                if price is None:
                    price = offers.get("lowPrice")
                if price is not None:
                    result["price"] = clean_text(price)

        if "@graph" in data:
            process(data["@graph"])

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            raw = script.string or script.get_text()
            process(json.loads(raw))
        except (json.JSONDecodeError, TypeError, ValueError):
            continue

    return result


# ============================================================
# 9. META EXTRACTION
# ============================================================

def extract_meta(soup):
    result = {"price": None, "description": None}

    for key in ["product:price:amount", "og:price:amount"]:
        tag = soup.find("meta", attrs={"property": key})
        if tag and tag.get("content"):
            result["price"] = clean_text(tag["content"])
            break

    description_tags = [
        ("property", "og:description"),
        ("name", "description")
    ]

    for attr, key in description_tags:
        tag = soup.find("meta", attrs={attr: key})
        if tag and tag.get("content"):
            result["description"] = clean_text(tag["content"])
            break

    return result


# ============================================================
# 10. HTML FALLBACK EXTRACTION
# ============================================================

def extract_html(soup):
    result = {"price": None, "description": None}

    description_selectors = [
        "[class*='product-detail']",
        "[class*='description']",
        "[class*='product-description']"
    ]

    for selector in description_selectors:
        for element in soup.select(selector):
            value = clean_text(
                element.get_text(separator=" ", strip=True)
            )
            if value and len(value) > 30:
                result["description"] = value
                break
        if result["description"]:
            break

    # Fallback này có thể lấy nhầm giá vận chuyển/giá liên quan.
    # Vì vậy chỉ dùng khi JSON-LD và meta không có giá.
    for element in soup.select("[class*='price']"):
        value = clean_text(
            element.get_text(separator=" ", strip=True)
        )
        if value and re.search(r"\d", value):
            result["price"] = value
            break

    return result


# ============================================================
# 11. CHALLENGE / CAPTCHA DETECTION
# ============================================================

def is_challenge_page(driver, soup):
    current_url = (driver.current_url or "").lower()
    title = (driver.title or "").lower()
    text = soup.get_text(separator=" ", strip=True).lower()

    url_markers = [
        "captcha",
        "verify",
        "challenge"
    ]

    text_markers = [
        "verify you are human",
        "security verification",
        "captcha verification",
        "xác minh bảo mật",
        "xác minh bạn không phải",
        # Shopee đôi khi không hiện ô kéo CAPTCHA mà chỉ hiện hộp lỗi này.
        "vui lòng thử lại sau",
        "chưa thể hoàn tất xác thực lúc này",
        "please try again later"
    ]

    if any(marker in current_url for marker in url_markers):
        return True

    if any(marker in title for marker in text_markers):
        return True

    if any(marker in text for marker in text_markers):
        return True

    # Một số trang xác minh có iframe/form riêng.
    challenge_selectors = [
        "iframe[src*='captcha']",
        "iframe[src*='verify']",
        "[class*='captcha']",
        "[id*='captcha']"
    ]

    for selector in challenge_selectors:
        if soup.select_one(selector):
            return True

    return False


# ============================================================
# 12. SAVE RESULTS
# ============================================================

def save_results(results):
    if not results:
        return

    df = pd.DataFrame(results)

    # Ghi file tạm rồi thay thế để giảm nguy cơ file dở dang.
    temp_excel = OUTPUT_EXCEL.with_name(
        OUTPUT_EXCEL.stem + ".tmp.xlsx"
    )
    temp_csv = OUTPUT_CSV.with_name(
        OUTPUT_CSV.stem + ".tmp.csv"
    )

    df.to_excel(temp_excel, index=False)
    df.to_csv(temp_csv, index=False, encoding="utf-8-sig")

    temp_excel.replace(OUTPUT_EXCEL)
    temp_csv.replace(OUTPUT_CSV)

    logger.info("Đã lưu %d dòng vào file kết quả.", len(df))


def load_existing_results():
    if not RESUME_EXISTING or not OUTPUT_CSV.exists():
        return []
    try:
        df = pd.read_csv(OUTPUT_CSV, dtype=str).fillna("")
        rows = df.to_dict("records")
        logger.info("Đã nạp %d dòng kết quả cũ để tiếp tục.", len(rows))
        return rows
    except Exception:
        logger.exception("Không đọc được kết quả cũ; bắt đầu từ đầu.")
        return []


def wait_for_manual_captcha(driver, expected_url):
    print("\nShopee đang yêu cầu xác minh hoặc đang giới hạn truy cập.")
    print("Nếu thấy nút 'Thử Lại', hãy bấm trên Chrome và hoàn tất xác minh nếu có.")
    print("Crawler tự kiểm tra; khi xác minh xong sẽ tiếp tục, không cần nhấn Enter.")
    deadline = time.monotonic() + MANUAL_CAPTCHA_TIMEOUT
    clear_checks = 0
    while time.monotonic() < deadline:
        try:
            page_source = driver.page_source
            if not isinstance(page_source, str):
                logger.warning("Chrome không trả HTML khi đang chờ xác minh.")
                return False

            soup = BeautifulSoup(page_source, "lxml")
            expected_path = urlparse(expected_url).path.rstrip('/')
            current_path = urlparse(driver.current_url).path.rstrip('/')
            if (not is_challenge_page(driver, soup)
                    and current_path == expected_path
                    and soup.select_one("h1")):
                clear_checks += 1
                if clear_checks >= 3:
                    logger.info("Trang xác minh đã đóng, tiếp tục crawl.")
                    return True
            else:
                clear_checks = 0
        except WebDriverException as exc:
            logger.warning(
                "Mất kết nối Chrome khi chờ xác minh: %s",
                str(exc)[:300]
            )
            return False
        time.sleep(2)
    logger.warning("Hết thời gian chờ CAPTCHA thủ công.")
    return False


# ============================================================
# 13. CRAWL ONE PRODUCT
# ============================================================

def crawl_product(driver, product, navigate=True):
    url = product["product_url"]

    logger.info(
        "Crawl product_id=%s | %s",
        product["product_id"],
        url
    )

    try:
        if navigate:
            driver.get(url)

        WebDriverWait(driver, PAGE_TIMEOUT).until(
            lambda d: d.execute_script(
                "return document.readyState"
            ) in ("interactive", "complete")
        )

        random_delay(
            PAGE_LOAD_WAIT_MIN,
            PAGE_LOAD_WAIT_MAX,
            "Chờ nội dung trang tải"
        )

        soup = BeautifulSoup(driver.page_source, "lxml")

        if is_challenge_page(driver, soup):
            logger.warning("Phát hiện trang CAPTCHA/xác minh.")
            return {
                "shopee_price": None,
                "shopee_description": None,
                "crawl_status": "CHALLENGE"
            }

        json_data = extract_json_ld(soup)
        meta_data = extract_meta(soup)
        html_data = extract_html(soup)

        price = (
            json_data["price"]
            or meta_data["price"]
            or html_data["price"]
        )

        description = (
            json_data["description"]
            or meta_data["description"]
            or html_data["description"]
        )

        if price and description:
            status = "SUCCESS"
        elif price:
            status = "MISSING_DESCRIPTION"
        elif description:
            status = "MISSING_PRICE"
        else:
            status = "DATA_NOT_FOUND"

        return {
            "shopee_price": price,
            "shopee_description": description,
            "crawl_status": status
        }

    except TimeoutException:
        logger.error("Timeout khi tải: %s", url)
        return {
            "shopee_price": None,
            "shopee_description": None,
            "crawl_status": "TIMEOUT"
        }

    except WebDriverException as exc:
        logger.error("WebDriver error: %s", str(exc)[:300])
        return {
            "shopee_price": None,
            "shopee_description": None,
            "crawl_status": "WEBDRIVER_ERROR"
        }

    except Exception as exc:
        logger.exception("Lỗi khi crawl sản phẩm.")
        return {
            "shopee_price": None,
            "shopee_description": None,
            "crawl_status": f"ERROR: {str(exc)[:150]}"
        }


# ============================================================
# 14. MAIN
# ============================================================

def main():
    driver = None
    results = load_existing_results()

    try:
        products = prepare_products()
        driver = create_driver()

        # Đăng nhập trước khi bắt đầu crawl.
        if not wait_for_login(driver):
            logger.error("Không xác nhận được đăng nhập. Dừng chương trình.")
            return

        total = len(products)
        completed_ids = {
            str(r.get("product_id", ""))
            for r in results
            if r.get("crawl_status") == "SUCCESS"
        }
        logger.info("Bắt đầu crawl %d sản phẩm.", total)

        for index, (_, product) in enumerate(
            products.iterrows(),
            start=1
        ):
            if str(product["product_id"]) in completed_ids:
                logger.info("Bỏ qua product_id=%s đã có kết quả.", product["product_id"])
                continue
            logger.info(
                "========== PRODUCT %d/%d ==========",
                index,
                total
            )

            result = crawl_product(driver, product)

            row = {
                "product_id": product["product_id"],
                "product_name": product["product_name"],
                "product_url": product["product_url"],
                "original_price": product["price"],
                "shopee_price": result["shopee_price"],
                "original_description": product["description"],
                "shopee_description": result["shopee_description"],
                "crawl_status": result["crawl_status"],
                "crawl_time": datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            }

            results.append(row)

            # Lưu ngay sau mỗi sản phẩm.
            save_results(results)

            logger.info(
                "product_id=%s | status=%s | price=%s",
                row["product_id"],
                row["crawl_status"],
                row["shopee_price"]
            )

            # Khi có CAPTCHA: lưu dữ liệu và dừng, không tiếp tục truy cập.
            if STOP_ON_CHALLENGE and result["crawl_status"] == "CHALLENGE":
                if not wait_for_manual_captcha(driver, product["product_url"]):
                    logger.warning("Dừng crawler sau khi chờ CAPTCHA.")
                    break
                result = crawl_product(driver, product, navigate=False)
                row["shopee_price"] = result["shopee_price"]
                row["shopee_description"] = result["shopee_description"]
                row["crawl_status"] = result["crawl_status"]
                results[-1] = row
                save_results(results)
                if result["crawl_status"] == "CHALLENGE":
                    logger.warning("CAPTCHA chưa hoàn tất; dừng để tránh lặp vô hạn.")
                    break

            if index >= total:
                break

            # Nghỉ dài sau mỗi nhóm sản phẩm.
            if index % BATCH_SIZE == 0:
                random_delay(
                    BATCH_BREAK_MIN,
                    BATCH_BREAK_MAX,
                    f"Nghỉ sau nhóm {index // BATCH_SIZE}"
                )
            else:
                random_delay(
                    MIN_DELAY,
                    MAX_DELAY,
                    "Nghỉ giữa các sản phẩm"
                )

        logger.info("Kết thúc lượt crawl.")

    except KeyboardInterrupt:
        logger.warning("Người dùng chủ động dừng crawler.")

    except Exception:
        logger.exception("Crawler gặp lỗi nghiêm trọng.")

    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

        save_results(results)
        logger.info("Đã đóng Chrome và lưu kết quả cuối cùng.")


# ============================================================
# 15. ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()
