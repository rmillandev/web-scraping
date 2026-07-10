from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36 ImageScraper/1.0"
)

IMAGE_EXTENSIONS = {
    ".apng",
    ".avif",
    ".bmp",
    ".gif",
    ".ico",
    ".jpeg",
    ".jpg",
    ".png",
    ".svg",
    ".tif",
    ".tiff",
    ".webp",
}

CONTENT_TYPE_EXTENSIONS = {
    "image/apng": ".apng",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/gif": ".gif",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/svg+xml": ".svg",
    "image/tiff": ".tiff",
    "image/vnd.microsoft.icon": ".ico",
    "image/webp": ".webp",
    "image/x-icon": ".ico",
}

IMAGE_ATTRS = (
    "src",
    "data-src",
    "data-original",
    "data-lazy-src",
    "data-url",
    "data-full",
    "data-image",
    "poster",
)

SRCSET_ATTRS = ("srcset", "data-srcset")
META_IMAGE_KEYS = {
    "og:image",
    "og:image:url",
    "twitter:image",
    "twitter:image:src",
    "image",
}

CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)
SAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


@dataclass(frozen=True)
class ImageCandidate:
    url: str
    source: str


@dataclass
class DownloadResult:
    status: str
    url: str
    path: Path | None = None
    reason: str = ""


class ImageLinkParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self._items: list[ImageCandidate] = []
        self._seen: set[str] = set()

    @property
    def items(self) -> list[ImageCandidate]:
        return self._items

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {name.lower(): value or "" for name, value in attrs if name}
        tag = tag.lower()

        for name in IMAGE_ATTRS:
            if name in attr:
                self._add(attr[name], f"{tag}[{name}]")

        for name in SRCSET_ATTRS:
            if name in attr:
                for srcset_url in split_srcset(attr[name]):
                    self._add(srcset_url, f"{tag}[{name}]")

        if "style" in attr:
            for style_url in extract_css_urls(attr["style"]):
                self._add(style_url, f"{tag}[style]")

        if tag == "meta":
            meta_key = (
                attr.get("property")
                or attr.get("name")
                or attr.get("itemprop")
                or ""
            ).lower()
            if meta_key in META_IMAGE_KEYS and attr.get("content"):
                self._add(attr["content"], f"meta[{meta_key}]")

        if tag in {"a", "link"} and attr.get("href"):
            rel = attr.get("rel", "").lower()
            href = attr["href"]
            if looks_like_image_url(href) or any(
                token in rel for token in ("icon", "image", "preload")
            ):
                self._add(href, f"{tag}[href]")

    def _add(self, raw_url: str, source: str) -> None:
        url = normalize_asset_url(raw_url, self.base_url)
        if not url or url in self._seen:
            return
        self._seen.add(url)
        self._items.append(ImageCandidate(url=url, source=source))


def split_srcset(value: str) -> Iterable[str]:
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        yield part.split()[0]


def extract_css_urls(value: str) -> Iterable[str]:
    for match in CSS_URL_RE.finditer(value):
        found = match.group(2).strip()
        if found:
            yield found


def normalize_asset_url(raw_url: str, base_url: str) -> str | None:
    raw_url = raw_url.strip()
    if not raw_url:
        return None

    lowered = raw_url.lower()
    if lowered.startswith(("data:", "blob:", "javascript:", "mailto:", "tel:", "#")):
        return None

    absolute = urljoin(base_url, raw_url)
    absolute, _fragment = urldefrag(absolute)
    return absolute


def normalize_page_input(value: str) -> str:
    value = value.strip()
    local_path = Path(value)
    if local_path.exists():
        return local_path.resolve().as_uri()

    parsed = urlparse(value)
    if parsed.scheme in {"http", "https", "file"}:
        return value

    if "://" not in value:
        return f"https://{value}"

    return value


def request_headers(user_agent: str, referer: str | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,image/avif,image/webp,image/apng,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    return headers


def fetch_html(page_url: str, timeout: int, user_agent: str) -> tuple[str, str]:
    request = Request(page_url, headers=request_headers(user_agent))
    with urlopen(request, timeout=timeout) as response:
        raw = response.read()
        final_url = response.geturl()
        encoding = response.headers.get_content_charset() or "utf-8"
        html = raw.decode(encoding, errors="replace")
    return html, final_url


def discover_images(page_url: str, timeout: int, user_agent: str) -> list[ImageCandidate]:
    html, final_url = fetch_html(page_url, timeout=timeout, user_agent=user_agent)
    parser = ImageLinkParser(final_url)
    parser.feed(html)
    return parser.items


def looks_like_image_url(url: str) -> bool:
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix.lower()
    return suffix in IMAGE_EXTENSIONS


def extension_from_content_type(content_type: str) -> str | None:
    clean_type = content_type.split(";", 1)[0].strip().lower()
    return CONTENT_TYPE_EXTENSIONS.get(clean_type)


def filename_from_url(url: str, content_type: str) -> str:
    parsed = urlparse(url)
    raw_name = unquote(Path(parsed.path).name) or "image"
    raw_name = raw_name.split("?", 1)[0].strip()
    raw_name = SAFE_NAME_RE.sub("_", raw_name).strip(" .")

    if not raw_name:
        raw_name = "image"

    path_name = Path(raw_name)
    suffix = path_name.suffix.lower()
    content_suffix = extension_from_content_type(content_type)

    if suffix not in IMAGE_EXTENSIONS:
        suffix = content_suffix or ".img"
        stem = SAFE_NAME_RE.sub("_", path_name.stem or "image").strip(" .") or "image"
        raw_name = f"{stem}{suffix}"
    elif content_suffix and suffix == ".img":
        raw_name = f"{path_name.stem}{content_suffix}"

    if len(raw_name) > 120:
        short_stem = Path(raw_name).stem[:100].rstrip(" .") or "image"
        raw_name = f"{short_stem}{Path(raw_name).suffix}"

    return raw_name


def unique_path(path: Path, overwrite: bool) -> Path:
    if overwrite or not path.exists():
        return path

    stem = path.stem or "image"
    suffix = path.suffix
    parent = path.parent
    counter = 2

    while True:
        candidate = parent / f"{stem}-{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def safe_folder_name(value: str) -> str:
    value = SAFE_NAME_RE.sub("_", value).strip(" .")
    return value or "local"


def output_dir_for_page(base_output: Path, page_url: str, flat: bool) -> Path:
    if flat:
        return base_output

    parsed = urlparse(page_url)
    host = parsed.netloc or "local"
    return base_output / safe_folder_name(host)


def download_image(
    candidate: ImageCandidate,
    page_url: str,
    destination: Path,
    timeout: int,
    user_agent: str,
    overwrite: bool,
    min_bytes: int,
) -> DownloadResult:
    headers = request_headers(user_agent, referer=page_url)
    headers["Accept"] = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    request = Request(candidate.url, headers=headers)

    try:
        with urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            content_length = response.headers.get("Content-Length")

            if not is_acceptable_image(candidate.url, content_type):
                return DownloadResult(
                    status="skipped",
                    url=candidate.url,
                    reason=f"no parece imagen ({content_type or 'sin Content-Type'})",
                )

            if content_length and min_bytes and int(content_length) < min_bytes:
                return DownloadResult(
                    status="skipped",
                    url=candidate.url,
                    reason=f"muy pequena ({content_length} bytes)",
                )

            filename = filename_from_url(candidate.url, content_type)
            destination.mkdir(parents=True, exist_ok=True)
            target = unique_path(destination / filename, overwrite=overwrite)

            written = 0
            with target.open("wb") as file:
                while True:
                    chunk = response.read(1024 * 64)
                    if not chunk:
                        break
                    written += len(chunk)
                    file.write(chunk)

            if min_bytes and written < min_bytes:
                target.unlink(missing_ok=True)
                return DownloadResult(
                    status="skipped",
                    url=candidate.url,
                    reason=f"muy pequena ({written} bytes)",
                )

            return DownloadResult(status="saved", url=candidate.url, path=target)
    except HTTPError as exc:
        return DownloadResult(status="failed", url=candidate.url, reason=f"HTTP {exc.code}")
    except (OSError, URLError, ValueError) as exc:
        return DownloadResult(status="failed", url=candidate.url, reason=str(exc))


def is_acceptable_image(url: str, content_type: str) -> bool:
    clean_type = content_type.split(";", 1)[0].strip().lower()
    return clean_type.startswith("image/") or looks_like_image_url(url)


def read_urls_from_file(path: Path) -> list[str]:
    urls: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cleaned = line.strip()
        if cleaned and not cleaned.startswith("#"):
            urls.append(cleaned)
    return urls


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extrae y descarga imagenes encontradas en una o varias paginas web."
    )
    parser.add_argument("urls", nargs="*", help="URL(s) o archivo HTML local a revisar.")
    parser.add_argument(
        "-f",
        "--url-file",
        type=Path,
        help="Archivo .txt con una URL por linea.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("downloads"),
        help="Carpeta donde se guardaran las imagenes. Default: downloads",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximo de imagenes por pagina. 0 significa sin limite.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=20,
        help="Segundos de espera por solicitud. Default: 20",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.25,
        help="Pausa entre descargas, en segundos. Default: 0.25",
    )
    parser.add_argument(
        "--min-bytes",
        type=int,
        default=0,
        help="Ignora archivos mas pequenos que este tamano en bytes. Default: 0",
    )
    parser.add_argument(
        "--flat",
        action="store_true",
        help="Guarda todo directo en la carpeta de salida, sin subcarpetas por dominio.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo muestra las imagenes encontradas, sin descargarlas.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Sobrescribe archivos existentes con el mismo nombre.",
    )
    parser.add_argument(
        "--user-agent",
        default=DEFAULT_USER_AGENT,
        help="User-Agent usado para las solicitudes HTTP.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])

    page_inputs = list(args.urls)
    if args.url_file:
        page_inputs.extend(read_urls_from_file(args.url_file))

    if not page_inputs:
        print("Debes indicar al menos una URL o usar --url-file.", file=sys.stderr)
        return 2

    total_saved = 0
    total_failed = 0
    total_skipped = 0

    for raw_page in page_inputs:
        page_url = normalize_page_input(raw_page)
        print(f"\nPagina: {page_url}")

        try:
            candidates = discover_images(
                page_url,
                timeout=args.timeout,
                user_agent=args.user_agent,
            )
        except HTTPError as exc:
            print(f"  Error HTTP al leer la pagina: {exc.code}", file=sys.stderr)
            total_failed += 1
            continue
        except (OSError, URLError, ValueError) as exc:
            print(f"  No se pudo leer la pagina: {exc}", file=sys.stderr)
            total_failed += 1
            continue

        if args.limit > 0:
            candidates = candidates[: args.limit]

        print(f"  Imagenes encontradas: {len(candidates)}")

        if args.dry_run:
            for item in candidates:
                print(f"  - {item.url} ({item.source})")
            continue

        page_output = output_dir_for_page(args.output, page_url, flat=args.flat)

        for index, candidate in enumerate(candidates, start=1):
            result = download_image(
                candidate=candidate,
                page_url=page_url,
                destination=page_output,
                timeout=args.timeout,
                user_agent=args.user_agent,
                overwrite=args.overwrite,
                min_bytes=args.min_bytes,
            )

            prefix = f"  [{index}/{len(candidates)}]"
            if result.status == "saved" and result.path:
                total_saved += 1
                print(f"{prefix} guardada: {result.path}")
            elif result.status == "skipped":
                total_skipped += 1
                print(f"{prefix} omitida: {result.reason}")
            else:
                total_failed += 1
                print(f"{prefix} fallo: {result.reason}")

            if args.delay > 0 and index < len(candidates):
                time.sleep(args.delay)

    print(
        "\nResumen: "
        f"{total_saved} guardadas, "
        f"{total_skipped} omitidas, "
        f"{total_failed} fallidas."
    )
    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
