import re
import time
from urllib.parse import unquote, urlparse

import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
HEADERS = {"User-Agent": USER_AGENT}
TIMEOUT = 10
IGNORED_EMAIL_PREFIXES = (
    "info@", "admin@", "support@", "webmaster@", "noreply@",
    "no-reply@", "help@", "contact@", "office@", "general@",
)


def search_faculty_page(name, university):
    query = f'"{name}" "{university}" faculty page'
    url = "https://www.google.com/search"
    params = {"q": query, "num": 5}

    try:
        time.sleep(2)
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException:
        return None

    soup = BeautifulSoup(resp.text, "html.parser")

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        if href.startswith("/url?q="):
            extracted = href.split("/url?q=")[1].split("&")[0]
            extracted = unquote(extracted)
            parsed = urlparse(extracted)
            if parsed.scheme in ("http", "https") and "google" not in parsed.netloc:
                return extracted

    return None


def scrape_faculty_page(url):
    result = {"email": None, "lab_blurb": None}

    try:
        time.sleep(2)
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException:
        return result

    soup = BeautifulSoup(resp.text, "html.parser")
    page_text = soup.get_text(separator=" ", strip=True)

    emails = re.findall(r"[\w.-]+@[\w.-]+\.\w+", page_text)
    for email in emails:
        if not email.lower().startswith(IGNORED_EMAIL_PREFIXES):
            result["email"] = email
            break

    research_section = None
    for heading in soup.find_all(re.compile(r"^h[1-6]$")):
        heading_text = heading.get_text(strip=True).lower()
        if "research" in heading_text:
            siblings = []
            for sibling in heading.find_next_siblings():
                if sibling.name and re.match(r"^h[1-6]$", sibling.name):
                    break
                text = sibling.get_text(strip=True)
                if text:
                    siblings.append(text)
            if siblings:
                research_section = " ".join(siblings)
                break

    if research_section:
        result["lab_blurb"] = research_section[:200].rsplit(" ", 1)[0]
    else:
        meta = soup.find("meta", attrs={"name": "description"})
        if meta and meta.get("content"):
            result["lab_blurb"] = meta["content"][:200].rsplit(" ", 1)[0]

    return result
