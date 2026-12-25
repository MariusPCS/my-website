#!/usr/bin/env python3
"""Minimal ProfitShare.ro affiliate API client.

Authentication (per the official ProfitShare API spec):
  - Headers: Date, X-PS-Client, X-PS-Accept: json, X-PS-Auth
  - X-PS-Auth = HMAC-SHA1(signature_string, api_key) as hex
  - signature_string = METHOD + endpoint + "/?" + query_string + "/" + api_user + date
  - date = RFC-2822 GMT (e.g. "Fri, 13 Jun 2026 08:00:00 GMT")

Only stdlib is used so the script runs in CI without extra deps.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request
from email.utils import formatdate

API_BASE = "https://api.profitshare.ro"
USER_AGENT = "TechPicksBot/1.0 (+https://mariuspcs.github.io/my-website/)"


class ProfitShareError(Exception):
    """Raised when the API returns an error payload."""


class ProfitShare:
    def __init__(self, api_user: str, api_key: str):
        if not api_user or not api_key:
            raise ValueError("ProfitShare requires both api_user and api_key.")
        self.api_user = api_user
        self.api_key = api_key

    def _request(self, endpoint: str, params: dict | None = None, method: str = "GET") -> dict:
        params = params or {}
        date = formatdate(localtime=False, usegmt=True)

        query_string = ""
        body = None
        if method == "GET" and params:
            # PHP builds http_build_query then urldecodes it for the signature.
            query_string = urllib.parse.unquote(urllib.parse.urlencode(params, doseq=True))
        elif method == "POST":
            body = urllib.parse.urlencode(params, doseq=True).encode()

        signature_string = f"{method}{endpoint}/?{query_string}/{self.api_user}{date}"
        auth = hmac.new(
            self.api_key.encode(), signature_string.encode(), hashlib.sha1
        ).hexdigest()

        url = f"{API_BASE}/{endpoint}/?{query_string}"
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Date", date)
        req.add_header("X-PS-Client", self.api_user)
        req.add_header("X-PS-Accept", "json")
        req.add_header("X-PS-Auth", auth)
        req.add_header("User-Agent", USER_AGENT)
        if method == "POST":
            req.add_header("Content-Type", "application/x-www-form-urlencoded")

        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))

        if isinstance(payload, dict) and payload.get("error"):
            err = payload["error"]
            raise ProfitShareError(err.get("message", str(err)))
        return payload.get("result", payload)

    # ── Public methods ──────────────────────────────────────────────────────

    def get_advertisers(self) -> dict:
        """Return the advertisers the affiliate is approved for, keyed by id."""
        return self._request("affiliate-advertisers")

    def get_products(self, advertiser_id, page: int = 1) -> dict:
        """One page of an advertiser's product feed (`affiliate-products`).

        The exact shape is confirmed by scripts/oferte_probe.py; callers should
        read it through oferte_feed.normalize(), which tolerates field aliases.
        """
        return self._request(
            "affiliate-products",
            {"filters[advertiser]": advertiser_id, "page": page},
        )

    def get_campaigns(self, page: int = 1) -> dict:
        """Active campaigns and vouchers (`affiliate-campaigns`)."""
        return self._request("affiliate-campaigns", {"page": page})

    def get_commissions(self, date_from: str, date_to: str, page: int = 1) -> dict:
        """Commissions between two YYYY-MM-DD dates (`affiliate-commissions`).

        The result can include order details: never print it in CI logs, which
        are public for this repo. oferte_feed.owner_report() strips it.
        """
        return self._request(
            "affiliate-commissions",
            {"filters[date_from]": date_from, "filters[date_to]": date_to, "page": page},
        )

    def create_link(self, url: str, name: str) -> dict:
        """Convert a destination URL into a tracking link.

        Returns a dict with keys: url, name, ps_url, final_url, ...
        `final_url` deep-links to the destination with affiliate tracking.
        Only works for advertisers the affiliate is approved for.
        """
        result = self._request("affiliate-links", {"url": url, "name": name}, method="POST")
        # API returns a list with one entry for a single url/name pair.
        if isinstance(result, list) and result:
            return result[0]
        return result


if __name__ == "__main__":
    # Smoke test: requires PROFITSHARE_API_USER / PROFITSHARE_API_KEY in env.
    import os
    import sys

    client = ProfitShare(
        os.environ.get("PROFITSHARE_API_USER", ""),
        os.environ.get("PROFITSHARE_API_KEY", ""),
    )
    try:
        advertisers = client.get_advertisers()
        names = [a.get("name") for a in advertisers.values()][:10]
        print(f"Approved advertisers ({len(advertisers)}): {', '.join(filter(None, names))}")
    except Exception as e:  # noqa: BLE001
        print(f"Error: {e}")
        sys.exit(1)
