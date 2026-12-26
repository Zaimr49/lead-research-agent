"""Turns whatever the user has, a CSV export or a pasted list, into websites to research."""
import csv
import io
import re
from dataclasses import dataclass
from urllib.parse import urlparse

MAX_LEADS = 25
HOST = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$")
# Profile links in an export point at these, not at the company's own website.
NOT_A_COMPANY = ("linkedin.com", "facebook.com", "twitter.com", "x.com", "instagram.com", "crunchbase.com")


@dataclass(frozen=True)
class Lead:
    host: str
    name: str = ""


def host_of(value: str) -> str:
    """The website's host, or "" when the value is not one."""
    value = value.strip().strip("<>\"'").lower()
    if not value or " " in value or "@" in value:
        return ""
    try:
        host = urlparse(value if "://" in value else f"https://{value}").hostname or ""
    except ValueError:
        return ""
    host = host.removeprefix("www.")
    blocked = any(host == site or host.endswith("." + site) for site in NOT_A_COMPANY)
    return host if HOST.match(host) and not blocked else ""


def read_leads(text: str) -> tuple[list[Lead], int]:
    """The companies found, without repeats, and how many rows had no usable website."""
    lines = [line for line in text.lstrip("\ufeff").splitlines() if line.strip()]
    if not lines:
        return [], 0
    separator = max(",;\t", key=lines[0].count)
    rows = [row for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=separator) if any(row)]
    if all(host_of(cell) for row in rows for cell in row if cell.strip()):  # only websites, however they are laid out
        rows = [[cell] for row in rows for cell in row if cell.strip()]
    width = max(map(len, rows))
    rows = [row + [""] * (width - len(row)) for row in rows]

    # The column with the most websites wins, whatever the export calls it.
    column = max(range(width), key=lambda i: sum(bool(host_of(row[i])) for row in rows))
    header = rows[0] if not host_of(rows[0][column]) and len(rows) > 1 and any(host_of(r[column]) for r in rows[1:]) else None
    names = [i for i, title in enumerate(header or []) if re.fullmatch(r"(company|company name|account|account name|organi[sz]ation)", title.strip(), re.I)]
    leads: dict[str, Lead] = {}
    skipped = 0
    for row in rows[1:] if header else rows:
        host = host_of(row[column])
        if host:
            leads.setdefault(host, Lead(host, row[names[0]].strip()[:80] if names else ""))
        else:
            skipped += 1
    return list(leads.values()), skipped
