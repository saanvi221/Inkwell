from urllib.parse import urlparse

ALLOWED_URL_SCHEMES = {"http", "https"}
MAX_POST_LINKS = 6
MAX_LINK_URL_LEN = 2048
MAX_LINK_LABEL_LEN = 120


def validate_http_url(
    raw_url: str | None,
    *,
    max_len: int = MAX_LINK_URL_LEN,
    field_name: str = "URL",
) -> tuple[str, str]:
    """Validate an http/https URL without performing any server-side request (no SSRF).

    Returns (normalized_url, clean_domain).
    """
    url = (raw_url or "").strip()
    if not url:
        raise ValueError(f"{field_name} cannot be empty.")
    if "\r" in url or "\n" in url or "\x00" in url:
        raise ValueError(f"{field_name} contains invalid control characters.")
    if len(url) > max_len:
        raise ValueError(f"{field_name} must be {max_len} characters or fewer.")

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_URL_SCHEMES:
        raise ValueError(f"{field_name} must start with http:// or https://.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError(f"{field_name} must include a valid hostname.")

    domain = hostname[4:] if hostname.startswith("www.") else hostname
    if len(domain) > 120:
        domain = domain[:120]
    return url, domain


def validate_cover_url_or_path(raw_url: str | None) -> str | None:
    """Allow empty, relative /media/<filename>, or valid http/https cover URL."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return None
    if "\r" in cleaned or "\n" in cleaned or "\x00" in cleaned:
        raise ValueError("Cover URL contains invalid control characters.")
    if cleaned.startswith("/media/") and ".." not in cleaned and "\\" not in cleaned:
        if len(cleaned) > 500:
            raise ValueError("Cover URL must be 500 characters or fewer.")
        return cleaned
    url, _ = validate_http_url(cleaned, max_len=500, field_name="Cover URL")
    return url


def validate_post_links(raw_links: object) -> list[dict]:
    """Validate up to 6 external live reference links for a post."""
    if raw_links is None:
        return []
    if not isinstance(raw_links, list):
        raise ValueError("Links must be a list of {label, url} objects.")
    if len(raw_links) > MAX_POST_LINKS:
        raise ValueError(f"A post may attach at most {MAX_POST_LINKS} live links.")

    cleaned: list[dict] = []
    for idx, item in enumerate(raw_links):
        if not isinstance(item, dict):
            raise ValueError("Each link must be an object with 'label' and 'url'.")
        raw_url = (item.get("url") or "").strip()
        raw_label = (item.get("label") or "").strip()
        if not raw_url and not raw_label:
            continue
        url, domain = validate_http_url(raw_url, max_len=MAX_LINK_URL_LEN, field_name="Link URL")
        label = raw_label or domain
        if "\r" in label or "\n" in label:
            raise ValueError("Link label contains invalid control characters.")
        if len(label) > MAX_LINK_LABEL_LEN:
            label = label[:MAX_LINK_LABEL_LEN]
        cleaned.append(
            {
                "label": label,
                "url": url,
                "domain": domain,
                "sort_order": idx,
            }
        )
    return cleaned
