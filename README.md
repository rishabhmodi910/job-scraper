# LinkedIn Job Scraper

A Selenium-based tool that scrapes LinkedIn job listings and enriches each posting with structured metadata — experience requirements, tech stack, salary range, work model, visa sponsorship, and freshness — exported to a clean CSV file.

## Features

- **Multi-URL support** — Scrape multiple LinkedIn search URLs in a single run
- **Smart analysis** — Automatically extracts from each job description:
  - Years of experience required (e.g. `3+`, `3-5`)
  - Tech stack / skills mentioned (90+ recognized keywords)
  - Work model: Remote, Hybrid, or Onsite
  - Visa sponsorship: Yes, No, or unmentioned
  - Salary range with min/max and period (yearly, hourly, monthly)
  - Posting age and freshness flag (Fresh vs. Stale)
- **Incremental saves** — Each job is written to CSV immediately; nothing is lost if interrupted
- **In-memory deduplication** — Skips already-scraped jobs across runs
- **Human-like behavior** — Randomized scroll counts, read delays, and page wait times
- **Persistent login** — Uses a local Chrome profile so you only log in once
- **Headless mode** — Run without a visible browser window after initial login
- **CLI overrides** — Pass `--url`, `--pages`, or `--headless` from the command line
- **Retry logic** — Automatic retries with exponential backoff for transient failures

## Requirements

- Python 3.10+
- Google Chrome browser installed
- Internet connection

## Installation

```bash
# Clone the repository
git clone https://github.com/YOUR_USERNAME/linkedin-job-scraper.git
cd linkedin-job-scraper

# Create a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate   # macOS / Linux
# venv\Scripts\activate    # Windows

# Install dependencies
pip install -r requirements.txt
```

## Quick Start

### 1. Add your search URLs

Open `linkedin.py` and add one or more LinkedIn job search URLs to the `SEARCH_URLS` list:

```python
SEARCH_URLS = [
    "https://www.linkedin.com/jobs/search/?keywords=Software%20Engineer&f_TPR=r86400",
    "https://www.linkedin.com/jobs/search/?keywords=Data%20Scientist&geoId=103644278",
]
```

> **Tip:** Perform a search on LinkedIn, apply your desired filters (location, date posted, experience level, etc.), then copy the URL from your browser's address bar.

### 2. First run (visible browser)

```bash
python linkedin.py
```

A Chrome window will open. If prompted, **log in to LinkedIn** — the session is saved to a local profile, so you won't need to log in again.

### 3. Subsequent runs (headless)

Once logged in, you can run in headless mode:

```bash
python linkedin.py --headless
```

Or set `HEADLESS_MODE = True` at the top of the script.

## Usage

```
python linkedin.py [--url URL] [--pages N] [--headless]
```

| Flag | Description |
|---|---|
| `--url URL` | Override `SEARCH_URLS` with a single URL |
| `--pages N` | Number of pages to scrape per URL (default: 7) |
| `--headless` | Run Chrome in headless mode |

### Examples

```bash
# Scrape 3 pages of Python developer jobs
python linkedin.py --url "https://www.linkedin.com/jobs/search/?keywords=Python%20Developer" --pages 3

# Run headless with default config
python linkedin.py --headless
```

## Output

Results are saved to `linkedin_jobs_log.csv` in the same directory as the script.

### CSV Columns

| Column | Description | Example |
|---|---|---|
| Timestamp | When the job was scraped | `2026-03-27 14:30` |
| Job Title | Position title | `Senior Software Engineer` |
| Company | Company name | `Google` |
| Link | Direct link to the job posting | `https://www.linkedin.com/jobs/view/123456` |
| Description | Full job description text | *(full text)* |
| Experience | Years of experience required | `3+`, `3-5`, `5` |
| Tech Stack | Recognized technologies mentioned | `Python, AWS, Docker, React` |
| Work Model | Remote / Hybrid / Onsite | `Remote` |
| Visa Sponsorship | Whether visa sponsorship is offered | `Yes`, `No`, or blank |
| Salary Min | Lower bound of salary range | `120000` |
| Salary Max | Upper bound of salary range | `180000` |
| Salary Period | Pay period | `yearly`, `hourly`, `monthly` |
| Posted Age | How long ago the job was posted | `2 days ago` |
| Freshness | Fresh (≤14 days) or Stale (>14 days) | `Fresh` |

## Configuration

All configuration is at the top of `linkedin.py`:

### Behavior Tuning

| Variable | Default | Description |
|---|---|---|
| `HEADLESS_MODE` | `False` | Run Chrome without a visible window |
| `MAX_PAGES` | `7` | Pages to scrape per search URL |
| `SCROLL_COUNT_MIN/MAX` | `3` / `7` | Randomized scroll count per page |
| `SCROLL_DELAY_MIN/MAX` | `2` / `20` | Seconds between scrolls |
| `READ_DELAY_MIN/MAX` | `10` / `55` | Seconds to "read" each job (anti-detection) |
| `PAGE_LOAD_MIN/MAX` | `4` / `7` | Seconds to wait after page navigation |
| `STALE_THRESHOLD_DAYS` | `14` | Jobs older than this are flagged as `Stale` |

### Tech Keywords

The `TECH_KEYWORDS` set contains ~90 recognized technologies. You can add or remove keywords to match your field:

```python
TECH_KEYWORDS = {
    "Python", "Java", "React", "AWS", ...
}
```

## Project Structure

```
linkedin-job-scraper/
├── linkedin.py              # Main scraper script
├── requirements.txt         # Python dependencies
├── README.md                # This file
├── LICENSE                  # MIT License
├── .gitignore               # Git ignore rules
├── chrome_profile/          # (auto-created) Chrome session data
├── linkedin_jobs_log.csv    # (auto-created) Scraped job data
└── linkedin_scraper.log     # (auto-created) Runtime log
```

## Troubleshooting

| Problem | Solution |
|---|---|
| `ModuleNotFoundError: No module named 'selenium'` | Run `pip install -r requirements.txt` |
| Browser opens but no jobs load | LinkedIn may require login — sign in manually in the browser window |
| CAPTCHA appears | Solve it manually; the script waits 60 seconds |
| Jobs repeat across pages | This was fixed with URL-based pagination; ensure you're on the latest version |
| Script runs but CSV is empty | Check `linkedin_scraper.log` for errors |
| Chrome crashes on startup | Delete the `chrome_profile/` folder and re-run (you'll need to log in again) |

## Disclaimer

This tool is intended for **personal, educational use only**. Automated scraping may violate [LinkedIn's Terms of Service](https://www.linkedin.com/legal/user-agreement). Use responsibly and at your own risk. The authors are not responsible for any consequences arising from the use of this tool.

## License

[MIT](LICENSE)
