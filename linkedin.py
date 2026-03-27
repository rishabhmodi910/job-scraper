#!/usr/bin/env python3
"""LinkedIn Job Scraper — scrape, analyze, and export job listings to CSV.

Automates a Chrome browser to collect job postings from LinkedIn search results,
enriching each listing with structured metadata:

  - Years of experience required
  - Tech stack / skills mentioned
  - Work model (Remote / Hybrid / Onsite)
  - Visa sponsorship stance
  - Salary range (min, max, period)
  - Posting age and freshness flag

Results are saved incrementally to a CSV file so nothing is lost if the script
is interrupted.  A persistent Chrome profile keeps you logged in across runs.

Usage:
    python linkedin.py                          # interactive (browser visible)
    python linkedin.py --headless               # headless mode
    python linkedin.py --url "https://..." --pages 5
"""
import csv
import re
import time
import os
import random
import logging
import argparse
from datetime import datetime
from urllib.parse import urlparse, urlencode, parse_qs, urlunparse
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
    WebDriverException,
)

# =================================================================
# LOGGING
# =================================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("linkedin_scraper.log", encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

# =================================================================
# CONFIGURATION
# =================================================================
# CHANGE THIS TO True AFTER you have run the script once and logged in!
HEADLESS_MODE = False
MAX_PAGES = 7  # How many pages of jobs to scrape PER URL (e.g., 7 pages * 25 jobs = 175 jobs)

# --- SEARCH CONFIGURATION ---
# Add as many LinkedIn Job Search URLs as you want here.
SEARCH_URLS = [
    # Paste your LinkedIn job search URL(s) here.
    # Tip: perform a search on LinkedIn, apply filters, then copy the URL.
    # Examples:
    # "https://www.linkedin.com/jobs/search/?keywords=Software%20Engineer&f_TPR=r86400",
    # "https://www.linkedin.com/jobs/search/?keywords=Data%20Scientist&geoId=103644278&f_TPR=r604800",
]

# --- BEHAVIOR CONFIGURATION ---
# Easily adjust these ranges to control the bot's speed and human-like behavior
SCROLL_COUNT_MIN, SCROLL_COUNT_MAX = 3, 7       # How many times to scroll down per page (Randomized)
SCROLL_DELAY_MIN, SCROLL_DELAY_MAX = 2, 20      # Wait time between scrolls (Seconds)
READ_DELAY_MIN, READ_DELAY_MAX = 10, 55         # Wait time to "read" description (Seconds)
PAGE_LOAD_MIN, PAGE_LOAD_MAX = 4, 7             # Wait time after clicking 'Next' page (Seconds)
INITIAL_LOAD_WAIT = 5                           # Initial wait for page load (Seconds)

# --- RETRY CONFIGURATION ---
MAX_RETRIES = 3
RETRY_BACKOFF = 2  # Seconds; doubles each attempt

JOBS_PER_PAGE = 25  # LinkedIn shows 25 jobs per page

# Paths anchored to the script's own directory so they work regardless of cwd
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
USER_DATA_DIR = os.path.join(SCRIPT_DIR, "chrome_profile")
CSV_FILE = os.path.join(SCRIPT_DIR, "linkedin_jobs_log.csv")
CSV_LINK_INDEX = 3  # Index of the 'Link' column in the CSV

# --- JOB ANALYSIS CONFIGURATION ---
STALE_THRESHOLD_DAYS = 14  # Jobs older than this are flagged as stale

TECH_KEYWORDS = {
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Go", "Golang",
    "Rust", "Ruby", "PHP", "Swift", "Kotlin", "Scala", "R", "MATLAB",
    "SQL", "NoSQL", "PostgreSQL", "MySQL", "MongoDB", "Redis", "Cassandra",
    "DynamoDB", "Elasticsearch", "SQLite", "Oracle", "MariaDB",
    "React", "Angular", "Vue", "Next.js", "Node.js", "Express", "Django",
    "Flask", "FastAPI", "Spring", "Rails", ".NET", "ASP.NET", "Laravel",
    "HTML", "CSS", "SASS", "Tailwind", "Bootstrap",
    "AWS", "Azure", "GCP", "Google Cloud", "Terraform", "Ansible",
    "Docker", "Kubernetes", "Jenkins", "CI/CD", "GitHub Actions", "GitLab CI",
    "Linux", "Unix", "Bash", "Shell",
    "TensorFlow", "PyTorch", "Scikit-learn", "Pandas", "NumPy", "Spark",
    "Hadoop", "Kafka", "Airflow", "dbt", "Snowflake", "Databricks",
    "Tableau", "Power BI", "Looker", "Excel",
    "REST", "GraphQL", "gRPC", "API", "Microservices",
    "Git", "Jira", "Confluence", "Figma", "Agile", "Scrum",
    "Machine Learning", "Deep Learning", "NLP", "Computer Vision", "LLM",
    "GenAI", "Generative AI", "Data Science", "Data Engineering",
    "ETL", "Data Pipeline", "Data Warehouse",
    "Salesforce", "SAP", "ServiceNow", "Workday", "HubSpot",
}

# Centralized Selectors for easier maintenance
SELECTORS = {
    "job_card": "job-card-container",
    "job_title": "job-card-list__title",
    "company": "job-card-container__primary-description",
    "details_pane": "job-details",
    "next_button_class": "artdeco-pagination__button--next",
    "next_button_aria": "button[aria-label='Next']",
    "scrollable_containers": ["jobs-search-results-list", "scaffold-layout__list-container"],
}


# =================================================================
# HELPERS
# =================================================================

def retry_action(action, retries=MAX_RETRIES, delay=RETRY_BACKOFF,
                 allowed_exceptions=(WebDriverException,)):
    """Call *action()* up to *retries* times with exponential backoff."""
    current_delay = delay
    for attempt in range(1, retries + 1):
        try:
            return action()
        except allowed_exceptions as exc:
            if attempt == retries:
                raise
            log.warning("Attempt %d/%d failed (%s). Retrying in %ds...",
                        attempt, retries, exc, current_delay)
            time.sleep(current_delay)
            current_delay *= 2


def load_seen_links():
    """Load already-scraped job links from the CSV so we can skip duplicates in-memory."""
    seen = set()
    if not os.path.exists(CSV_FILE):
        return seen
    try:
        with open(CSV_FILE, mode="r", newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if len(row) > CSV_LINK_INDEX:
                    seen.add(row[CSV_LINK_INDEX])
    except (OSError, csv.Error) as exc:
        log.warning("Could not load existing CSV for dedup: %s", exc)
    log.info("Loaded %d previously-scraped links for dedup.", len(seen))
    return seen


def setup_driver():
    """Initializes Chrome with a dedicated local profile."""
    chrome_options = Options()

    chrome_options.add_argument(f"--user-data-dir={USER_DATA_DIR}")

    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)

    if HEADLESS_MODE:
        chrome_options.add_argument("--headless=new")
        chrome_options.add_argument("--window-size=1920,1080")
    else:
        chrome_options.add_argument("--start-maximized")

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)

    driver.set_page_load_timeout(120)
    return driver


# =================================================================
# SCROLLING
# =================================================================

def find_scrollable_panel(driver):
    """Locate the scrollable job-list panel by walking up from the first job card."""
    try:
        first_card = driver.find_element(By.CLASS_NAME, SELECTORS["job_card"])

        panel = driver.execute_script("""
            var element = arguments[0];
            while (element) {
                var style = window.getComputedStyle(element);
                if (style.overflowY === 'scroll' || style.overflowY === 'auto' || style.overflowY === 'hidden') {
                    if (element.clientHeight > 200) {
                        return element;
                    }
                }
                element = element.parentElement;
            }
            return null;
        """, first_card)

        if panel:
            log.info("Identified the Job List container via DOM traversal.")
            return panel

        log.info("DOM traversal uncertain. Trying standard class names...")
        for cls in SELECTORS["scrollable_containers"]:
            try:
                return driver.find_element(By.CLASS_NAME, cls)
            except NoSuchElementException:
                continue

    except (NoSuchElementException, WebDriverException) as exc:
        log.warning("Could not locate scrollable panel: %s", exc)

    return None


def scroll_job_list(driver, panel):
    """Scroll the job-list panel a randomized number of times."""
    scrolls = random.randint(SCROLL_COUNT_MIN, SCROLL_COUNT_MAX)
    log.info("Scrolling job list (%d scrolls)...", scrolls)

    for i in range(scrolls):
        try:
            driver.execute_script(
                "arguments[0].scrollTop = arguments[0].scrollHeight", panel
            )
            sleep_time = random.uniform(SCROLL_DELAY_MIN, SCROLL_DELAY_MAX)
            log.info("  Scroll %d/%d — waiting %.2fs", i + 1, scrolls, sleep_time)
            time.sleep(sleep_time)
        except WebDriverException as exc:
            log.warning("Scroll error: %s", exc)
            break


# =================================================================
# JOB DESCRIPTION ANALYSIS
# =================================================================

def extract_experience_years(description):
    """Extract years-of-experience requirements from a job description.

    Returns a string like "3+", "3-5", "5", or "" if nothing found.
    """
    text = description.lower()

    range_pat = re.compile(
        r'(\d{1,2})\s*[-–to]+\s*(\d{1,2})\s*\+?\s*(?:years|yrs)',
    )
    m = range_pat.search(text)
    if m:
        return f"{m.group(1)}-{m.group(2)}"

    plus_pat = re.compile(
        r'(\d{1,2})\s*\+\s*(?:years|yrs)',
    )
    m = plus_pat.search(text)
    if m:
        return f"{m.group(1)}+"

    min_pat = re.compile(
        r'(?:minimum|at\s+least|min\.?)\s*(?:of\s+)?(\d{1,2})\s*(?:years|yrs)',
    )
    m = min_pat.search(text)
    if m:
        return f"{m.group(1)}+"

    plain_pat = re.compile(
        r'(\d{1,2})\s*(?:years|yrs)\s*(?:of\s+)?(?:experience|exp)',
    )
    m = plain_pat.search(text)
    if m:
        return m.group(1)

    return ""


def extract_salary_range(description):
    """Extract salary information and return (min, max, period).

    *period* is one of "yearly", "hourly", or "monthly".
    Returns ("", "", "") when nothing is found.
    """
    text = description.replace(",", "")

    period = "yearly"
    if re.search(r'(?:per|/)\s*(?:hour|hr)\b', text, re.IGNORECASE):
        period = "hourly"
    elif re.search(r'(?:per|/)\s*month\b', text, re.IGNORECASE):
        period = "monthly"

    k_range = re.compile(
        r'\$\s*(\d{2,4})\s*[kK]\s*[-–to]+\s*\$?\s*(\d{2,4})\s*[kK]',
    )
    m = k_range.search(text)
    if m:
        lo = int(m.group(1)) * 1000
        hi = int(m.group(2)) * 1000
        return str(lo), str(hi), period

    full_range = re.compile(
        r'\$\s*(\d[\d]*(?:\.\d{1,2})?)\s*[-–to]+\s*\$?\s*(\d[\d]*(?:\.\d{1,2})?)',
    )
    m = full_range.search(text)
    if m:
        return m.group(1), m.group(2), period

    single_k = re.compile(r'\$\s*(\d[\d]*(?:\.\d{1,2})?)\s*[kK]')
    m = single_k.search(text)
    if m:
        val = int(float(m.group(1)) * 1000)
        return str(val), str(val), period

    single_full = re.compile(r'\$\s*(\d{4,}(?:\.\d{1,2})?)')
    m = single_full.search(text)
    if m:
        return m.group(1), m.group(1), period

    if period in ("hourly", "monthly"):
        single_rate = re.compile(r'\$\s*(\d+(?:\.\d{1,2})?)')
        m = single_rate.search(text)
        if m:
            return m.group(1), m.group(1), period

    return "", "", ""


def extract_tech_stack(description):
    """Return a comma-separated string of recognized tech keywords found in the description."""
    found = []
    for kw in sorted(TECH_KEYWORDS):
        pattern = re.compile(r'(?<![A-Za-z])' + re.escape(kw) + r'(?![A-Za-z])', re.IGNORECASE)
        if pattern.search(description):
            found.append(kw)
    return ", ".join(found)


def extract_work_model(description):
    """Classify as Remote / Hybrid / Onsite based on description keywords."""
    text = description.lower()

    if re.search(r'\bhybrid\b', text):
        return "Hybrid"
    if re.search(r'\bremote\b', text):
        if re.search(r'\bnot?\s+remote\b|\bno\s+remote\b', text):
            return "Onsite"
        return "Remote"
    if re.search(r'\bon[\s-]?site\b|\bin[\s-]?office\b|\bin[\s-]?person\b', text):
        return "Onsite"
    return ""


def extract_visa_info(description):
    """Check whether the posting mentions visa sponsorship, and if so whether it's offered."""
    text = description.lower()

    neg_prefix = (
        r"(?:no|not|without|unable\s+to|cannot|can't|don't|does\s+not|doesn't"
        r"|will\s+not|won't|do\s+not)"
    )
    negative_patterns = [
        re.compile(neg_prefix + r'\s+(?:provide|offer|support)?\s*(?:visa|immigration)\s*(?:sponsor|transfer)'),
        re.compile(neg_prefix + r'\s+(?:sponsor|transfer|provide|offer|support)\s+(?:visa|immigration|work\s+authorization)'),
    ]
    for pat in negative_patterns:
        if pat.search(text):
            return "No"

    positive_patterns = [
        re.compile(r'(?:visa|immigration)\s*(?:sponsor|transfer)'),
        re.compile(r'(?:sponsor|transfer)\s+(?:visa|immigration|work\s+authorization)'),
    ]
    for pat in positive_patterns:
        if pat.search(text):
            return "Yes"

    return ""


def extract_posting_age(driver, card):
    """Try to pull the 'Posted X ago' text from the card or the detail pane.

    LinkedIn renders this in several ways; we try the most common ones.
    """
    for strategy in [
        lambda: card.find_element(By.TAG_NAME, "time").text.strip(),
        lambda: card.find_element(
            By.CSS_SELECTOR, ".job-card-container__metadata-item--workplace-type"
        ).text.strip(),
        lambda: card.find_element(
            By.CSS_SELECTOR, "li.job-card-container__metadata-item"
        ).text.strip(),
    ]:
        try:
            text = strategy()
            if text and re.search(r'(?:ago|hour|day|week|month|minute|just\s+now|reposted)', text, re.IGNORECASE):
                return text
        except (NoSuchElementException, StaleElementReferenceException):
            continue

    try:
        detail_text = driver.find_element(By.ID, SELECTORS["details_pane"]).text
        m = re.search(
            r'((?:Reposted\s+)?(?:\d+\s+)?(?:minute|hour|day|week|month)s?\s+ago|just\s+now)',
            detail_text,
            re.IGNORECASE,
        )
        if m:
            return m.group(0).strip()
    except (NoSuchElementException, WebDriverException):
        pass

    return ""


def classify_freshness(posting_age_text):
    """Return 'Fresh' or 'Stale' based on STALE_THRESHOLD_DAYS, or '' if unknown."""
    if not posting_age_text:
        return ""

    text = posting_age_text.lower()

    if "just now" in text or "minute" in text or "hour" in text:
        return "Fresh"

    m = re.search(r'(\d+)\s*day', text)
    if m:
        return "Stale" if int(m.group(1)) > STALE_THRESHOLD_DAYS else "Fresh"

    m = re.search(r'(\d+)\s*week', text)
    if m:
        return "Stale" if int(m.group(1)) * 7 > STALE_THRESHOLD_DAYS else "Fresh"

    m = re.search(r'(\d+)\s*month', text)
    if m:
        return "Stale"

    return ""


# =================================================================
# CARD SCRAPING
# =================================================================

def click_card(driver, card):
    """Click a job card with a JS fallback, wrapped in retry logic."""
    def _click():
        try:
            card.click()
        except ElementClickInterceptedException:
            driver.execute_script("arguments[0].click();", card)

    retry_action(
        _click,
        allowed_exceptions=(
            StaleElementReferenceException,
            ElementClickInterceptedException,
            WebDriverException,
        ),
    )


def extract_card_data(driver, card):
    """Pull title, company, link, description, and posting age from a clicked job card."""
    try:
        title = card.find_element(By.CLASS_NAME, SELECTORS["job_title"]).text.strip()
    except NoSuchElementException:
        title = card.find_element(By.TAG_NAME, "strong").text.strip()

    try:
        company = card.find_element(By.CLASS_NAME, SELECTORS["company"]).text.strip()
    except NoSuchElementException:
        company = "Unknown"

    link = card.find_element(By.TAG_NAME, "a").get_attribute("href").split("?")[0]

    try:
        description = driver.find_element(By.ID, SELECTORS["details_pane"]).text.strip()
    except NoSuchElementException:
        description = "Description not found"

    posting_age = extract_posting_age(driver, card)

    return title, company, link, description, posting_age


def scrape_page_cards(driver, page_num, seen_links):
    """Iterate over every job card on the current page.

    Each job is written to CSV immediately after scraping so nothing is lost
    if the script is interrupted mid-page.  Returns the count of new jobs saved.
    """
    job_cards = driver.find_elements(By.CLASS_NAME, SELECTORS["job_card"])
    log.info("Found %d potential job cards on Page %d.", len(job_cards), page_num)

    saved_count = 0
    current_date = datetime.now().strftime("%Y-%m-%d %H:%M")

    for i, card in enumerate(job_cards):
        try:
            driver.execute_script(
                "arguments[0].scrollIntoView({block: 'center'});", card
            )
            time.sleep(0.5)

            click_card(driver, card)

            read_time = random.uniform(READ_DELAY_MIN, READ_DELAY_MAX)
            time.sleep(read_time)

            title, company, link, description, posting_age = extract_card_data(driver, card)

            if link in seen_links:
                log.info("  Skipped duplicate (%d/%d): %s", i + 1, len(job_cards), title)
                continue

            experience = extract_experience_years(description)
            tech_stack = extract_tech_stack(description)
            work_model = extract_work_model(description)
            visa = extract_visa_info(description)
            sal_min, sal_max, sal_period = extract_salary_range(description)
            freshness = classify_freshness(posting_age)

            row = [
                current_date, title, company, link, description,
                experience, tech_stack, work_model, visa,
                sal_min, sal_max, sal_period,
                posting_age, freshness,
            ]
            append_row_to_csv(row)
            seen_links.add(link)
            saved_count += 1

            log.info("  Saved (%d/%d): %s (read %.1fs) [%s]",
                     i + 1, len(job_cards), title, read_time, freshness or "age unknown")

        except StaleElementReferenceException:
            log.debug("Card %d went stale, skipping.", i + 1)
        except NoSuchElementException as exc:
            log.warning("Missing element on card %d: %s", i + 1, exc)
        except WebDriverException as exc:
            log.warning("WebDriver error on card %d: %s", i + 1, exc)

    log.info("Page %d complete: %d new jobs saved.", page_num, saved_count)
    return saved_count


# =================================================================
# PAGINATION
# =================================================================

def build_page_url(base_url, page_num):
    """Return *base_url* with its ``start`` query-param set for *page_num*.

    LinkedIn uses ``start=0`` for page 1, ``start=25`` for page 2, etc.
    """
    parsed = urlparse(base_url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    params["start"] = [str((page_num - 1) * JOBS_PER_PAGE)]
    new_query = urlencode(params, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def navigate_to_next_page(driver, panel, page_num, base_url):
    """Navigate to the next results page via URL and verify the page changed."""
    next_url = build_page_url(base_url, page_num + 1)
    log.info("Navigating to Page %d via URL: %s", page_num + 1, next_url)

    try:
        old_cards = driver.find_elements(By.CLASS_NAME, SELECTORS["job_card"])
        old_first_text = ""
        if old_cards:
            try:
                old_first_text = old_cards[0].text[:80]
            except (StaleElementReferenceException, WebDriverException):
                pass

        driver.get(next_url)

        load_wait = random.uniform(PAGE_LOAD_MIN, PAGE_LOAD_MAX)
        log.info("Waiting %.1fs for Page %d to load...", load_wait, page_num + 1)
        time.sleep(load_wait)

        wait = WebDriverWait(driver, 20)
        try:
            wait.until(EC.presence_of_element_located(
                (By.CLASS_NAME, SELECTORS["job_card"])
            ))
        except TimeoutException:
            log.warning("No job cards found on Page %d. May have reached the end.", page_num + 1)
            return False

        new_cards = driver.find_elements(By.CLASS_NAME, SELECTORS["job_card"])
        new_first_text = ""
        if new_cards:
            try:
                new_first_text = new_cards[0].text[:80]
            except (StaleElementReferenceException, WebDriverException):
                pass

        if old_first_text and new_first_text and old_first_text == new_first_text:
            log.warning("Page content appears unchanged — likely no more results.")
            return False

        log.info("Page %d loaded successfully (%d cards).", page_num + 1, len(new_cards))
        return True

    except WebDriverException as exc:
        log.error("Pagination error: %s", exc)
        return False


# =================================================================
# CSV I/O
# =================================================================

CSV_HEADER = [
    "Timestamp", "Job Title", "Company", "Link", "Description",
    "Experience", "Tech Stack", "Work Model", "Visa Sponsorship",
    "Salary Min", "Salary Max", "Salary Period",
    "Posted Age", "Freshness",
]


def ensure_csv_header():
    """Create the CSV file with a header row if it doesn't already exist."""
    if not os.path.isfile(CSV_FILE):
        with open(CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_HEADER)
        log.info("Created new CSV file with header: %s", CSV_FILE)


def append_row_to_csv(row):
    """Append a single row to the CSV and flush immediately."""
    with open(CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(row)
        f.flush()


def remove_csv_duplicates():
    """Deduplicate the CSV file based on the Job Link column."""
    if not os.path.exists(CSV_FILE):
        return

    log.info("--- FINAL STEP: REMOVING DUPLICATES ---")
    unique_rows = []
    seen_links = set()

    try:
        with open(CSV_FILE, mode="r", newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header:
                unique_rows.append(header)

            for row in reader:
                if len(row) > CSV_LINK_INDEX:
                    link = row[CSV_LINK_INDEX]
                    if link not in seen_links:
                        unique_rows.append(row)
                        seen_links.add(link)

        with open(CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerows(unique_rows)

        log.info("Cleaned duplicates. Total unique jobs in log: %d", len(unique_rows) - 1)

    except (OSError, csv.Error) as exc:
        log.error("Error removing duplicates: %s", exc)


# =================================================================
# MAIN SCRAPING LOGIC
# =================================================================

def process_search_url(driver, target_url, url_idx, total_urls, seen_links):
    """Handle one LinkedIn search URL: login detection, waiting, page loop."""
    log.info("=" * 56)
    log.info("PROCESSING SEARCH URL %d/%d", url_idx + 1, total_urls)
    log.info("URL: %s", target_url)
    log.info("=" * 56)

    def _load_url():
        driver.get(target_url)

    retry_action(_load_url, allowed_exceptions=(WebDriverException,))
    time.sleep(INITIAL_LOAD_WAIT)

    # --- LOGIN / CAPTCHA DETECTION ---
    current_url = driver.current_url.lower()
    login_keywords = ["login", "signup", "auth", "checkpoint", "challenge", "security", "verify"]

    if any(kw in current_url for kw in login_keywords) and not HEADLESS_MODE:
        log.warning("Login/Security page detected!")
        log.info("1. Please sign in or solve the captcha in the browser window.")
        log.info("2. Do NOT close the browser.")
        log.info("3. Waiting 60 seconds for you to finish...")
        time.sleep(60)

        log.info("Re-navigating to Job Search URL...")
        driver.get(target_url)
        time.sleep(INITIAL_LOAD_WAIT)

    # --- WAIT FOR JOB CARDS ---
    log.info("Waiting for jobs to appear...")
    wait = WebDriverWait(driver, 30)
    try:
        wait.until(EC.presence_of_element_located((By.CLASS_NAME, SELECTORS["job_card"])))
        log.info("Job cards detected!")
    except TimeoutException:
        if not HEADLESS_MODE:
            log.warning("Script didn't see job cards yet. Waiting 30 more seconds...")
            time.sleep(30)
        else:
            log.error("Timed out waiting for job cards (headless). Skipping URL.")
            return

    # --- PAGE LOOP ---
    for page_num in range(1, MAX_PAGES + 1):
        log.info("=== PROCESSING PAGE %d ===", page_num)

        panel = find_scrollable_panel(driver)
        if panel:
            scroll_job_list(driver, panel)
        else:
            log.warning("Could not find scroll bar. Scraping only currently visible jobs.")

        scrape_page_cards(driver, page_num, seen_links)

        if page_num < MAX_PAGES:
            if not navigate_to_next_page(driver, panel, page_num, target_url):
                break


def scrape_jobs():
    """Top-level entry point: set up driver, iterate URLs, clean up."""
    driver = None
    try:
        log.info("Starting scraper (Headless: %s)...", HEADLESS_MODE)
        if not HEADLESS_MODE:
            log.info("NOTE: Browser will open. Please log in to LinkedIn if prompted!")

        seen_links = load_seen_links()
        ensure_csv_header()
        driver = setup_driver()

        for url_idx, target_url in enumerate(SEARCH_URLS):
            process_search_url(driver, target_url, url_idx, len(SEARCH_URLS), seen_links)

    except KeyboardInterrupt:
        log.info("Script stopped by user (Ctrl+C). Closing safely...")
    except WebDriverException as exc:
        log.error("WebDriver error: %s", exc)
    except Exception as exc:
        log.error("AN UNEXPECTED ERROR OCCURRED: %s", exc, exc_info=True)

    finally:
        if driver:
            log.info("Closing driver...")
            driver.quit()
        remove_csv_duplicates()


# =================================================================
# CLI
# =================================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LinkedIn Job Scraper")
    parser.add_argument("--url", type=str, help="Target LinkedIn Job Search URL (overrides config)")
    parser.add_argument("--pages", type=int, help="Number of pages to scrape (overrides config)")
    parser.add_argument("--headless", action="store_true", help="Run in headless mode")

    args = parser.parse_args()

    if args.url:
        SEARCH_URLS = [args.url]
    if args.pages:
        MAX_PAGES = args.pages
    if args.headless:
        HEADLESS_MODE = True

    scrape_jobs()
