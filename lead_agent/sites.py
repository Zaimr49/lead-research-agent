"""Where pages come from. The agent only ever sees `read(url)`."""
import asyncio
import ipaddress
import json
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

MAX_CHARS = 12_000
MAX_BYTES = 3_000_000
AGENT = "lead-research-agent"


class PageError(Exception):
    """Shown to the agent, so it can try something else."""


@dataclass(frozen=True)
class Page:
    url: str
    text: str
    links: list[str]


class Site(Protocol):
    home: str

    async def read(self, url: str) -> Page: ...


def bare_host(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def parse(url: str, html: str) -> Page:
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        link = urldefrag(urljoin(url, a["href"])).url
        if bare_host(link) == bare_host(url) and link not in links:
            links.append(link)
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return Page(url, " ".join(soup.get_text(" ").split())[:MAX_CHARS], links[:60])


class LiveSite:
    """Reads one public website. Refuses other hosts, private addresses and robots.txt exclusions."""

    def __init__(self, home: str):
        self.home = home if "://" in home else f"https://{home}"
        self._client = httpx.AsyncClient(timeout=20, headers={"User-Agent": AGENT})
        self._robots: RobotFileParser | None = None

    async def _get(self, url: str) -> httpx.Response:
        """The page, after redirects. It connects to the exact address that was checked, so a name cannot change where it points in between."""
        for _ in range(5):
            parts = urlparse(url)
            if parts.scheme not in ("http", "https") or bare_host(url) != bare_host(self.home):
                raise PageError("Only pages on the company's own website can be read.")
            address = await self._public_address(parts.hostname)
            target = httpx.URL(url).copy_with(host=address)
            host = httpx.URL(url).netloc.decode()
            async with self._client.stream("GET", target, headers={"Host": host}, extensions={"sni_hostname": httpx.URL(url).raw_host.decode()}) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise PageError("The page is too large.")
                return httpx.Response(response.status_code, headers={"content-type": response.headers.get("content-type", "")}, content=body, request=httpx.Request("GET", url))
        raise PageError("Too many redirects.")

    @staticmethod
    async def _public_address(host: str) -> str:
        try:
            found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as error:
            raise PageError("That address does not exist.") from error
        if not all(ipaddress.ip_address(info[4][0]).is_global for info in found):
            raise PageError("That address is not public.")
        return next((info[4][0] for info in found if info[0] == socket.AF_INET), found[0][4][0])

    async def _allowed(self, url: str) -> bool:
        if self._robots is None:
            robots = RobotFileParser()
            try:
                response = await self._get(urljoin(self.home, "/robots.txt"))
                robots.parse(response.text.splitlines() if response.status_code == 200 else [])
            except (httpx.HTTPError, PageError):
                robots.parse([])
            self._robots = robots
        return self._robots.can_fetch(AGENT, url)

    async def read(self, url: str) -> Page:
        try:
            if not await self._allowed(url):
                raise PageError("The website's robots.txt does not allow this page.")
            response = await self._get(url)
        except httpx.HTTPError as error:
            raise PageError("The page could not be loaded.") from error
        if response.status_code >= 400:
            raise PageError(f"The page returned status {response.status_code}.")
        if "html" not in response.headers.get("content-type", ""):
            raise PageError("That link is not a web page.")
        return parse(str(response.request.url), response.text)


class SavedSite:
    """A made-up website from the test set, so the right answers are known."""

    def __init__(self, home: str, pages: dict[str, str]):
        self.home, self._pages = home, pages

    async def read(self, url: str) -> Page:
        key = url.rstrip("/")
        if key not in self._pages:
            raise PageError("The page returned status 404.")
        return parse(key, self._pages[key])


def load_cases(path: str | Path) -> list[dict]:
    return json.loads(Path(path).read_text())
