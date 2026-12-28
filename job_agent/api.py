"""Client für die offizielle Jobsuche-API der Bundesagentur für Arbeit.

Community-Dokumentation: https://github.com/bundesAPI/jobsuche-api
Der Standard-Key ist der öffentliche Key der Jobsuche-Webanwendung der BA —
kein Scraping, kein Umgehen von Zugriffsschutz. Sollte der Key rotiert
werden, kann über die Umgebungsvariable JOBSUCHE_API_KEY ein neuer gesetzt
werden.
"""

import base64
import math
import os
import time
from typing import Any

import requests

BASE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4"
PUBLIC_API_KEY = "jobboerse-jobsuche"
USER_AGENT = "calculator-ci-cd-job-agent (persoenliche Jobsuche)"
JOBDETAIL_WEB_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"


class JobsucheAuthError(RuntimeError):
    """401/403 von der API — vermutlich wurde der öffentliche Key rotiert."""


class JobsucheResponseError(RuntimeError):
    """Die Jobsuche-API hat eine unerwartete oder ungültige Antwort geliefert."""


def encode_refnr(refnr: str) -> str:
    """Referenznummer wie von der Jobsuche-Webanwendung base64url-kodieren."""
    return base64.urlsafe_b64encode(refnr.encode("utf-8")).decode("ascii")


class JobsucheClient:
    def __init__(
        self,
        api_key: str | None = None,
        session: requests.Session | None = None,
        delay_seconds: float = 1.0,
        max_retries: int = 3,
        backoff_seconds: float = 2.0,
    ) -> None:
        if not isinstance(max_retries, int) or isinstance(max_retries, bool) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")
        if (
            not isinstance(delay_seconds, (int, float))
            or isinstance(delay_seconds, bool)
            or not math.isfinite(delay_seconds)
            or delay_seconds < 0
        ):
            raise ValueError("delay_seconds must be a finite non-negative number")
        if (
            not isinstance(backoff_seconds, (int, float))
            or isinstance(backoff_seconds, bool)
            or not math.isfinite(backoff_seconds)
            or backoff_seconds < 0
        ):
            raise ValueError("backoff_seconds must be a finite non-negative number")
        self.api_key = api_key or os.environ.get("JOBSUCHE_API_KEY") or PUBLIC_API_KEY
        self.session = session if session is not None else requests.Session()
        self.delay_seconds = delay_seconds
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self._last_request_ts = 0.0

    def _throttle(self) -> None:
        wait = self._last_request_ts + self.delay_seconds - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_request_ts = time.monotonic()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{BASE_URL}/{path}"
        headers = {
            "X-API-Key": self.api_key,
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        last_error = None
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=30)
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * (2 ** attempt))
                continue
            if resp.status_code in (401, 403):
                raise JobsucheAuthError(
                    f"HTTP {resp.status_code} von der Jobsuche-API. Der öffentliche "
                    "API-Key wurde vermutlich rotiert — aktuellen Key unter "
                    "https://github.com/bundesAPI/jobsuche-api nachschlagen und als "
                    "Umgebungsvariable JOBSUCHE_API_KEY setzen."
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                last_error = f"HTTP {resp.status_code}"
                if attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * (2 ** attempt))
                continue
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError as exc:
                raise JobsucheResponseError(
                    f"Ungültiges JSON von der Jobsuche-API ({path})."
                ) from exc
            if not isinstance(data, dict):
                raise JobsucheResponseError(
                    f"Unerwartetes Antwortformat von der Jobsuche-API ({path}); "
                    "ein JSON-Objekt wurde erwartet."
                )
            return data
        raise RuntimeError(
            f"Jobsuche-API nach {self.max_retries + 1} Versuchen nicht erreichbar: {last_error}"
        )

    def search(
        self,
        was: str | None = None,
        wo: str | None = None,
        umkreis: int | None = None,
        arbeitszeit: str | None = None,
        veroeffentlichtseit: int | None = None,
        angebotsart: int = 1,
        max_results: int = 200,
    ) -> list[dict[str, Any]]:
        """Stellenangebote suchen; paginiert und nach refnr dedupliziert."""
        if not isinstance(max_results, int) or isinstance(max_results, bool) or max_results < 1:
            raise ValueError("max_results must be a positive integer")
        results = []
        seen = set()
        page, size = 1, 100
        while len(results) < max_results:
            params = {"page": page, "size": size, "angebotsart": angebotsart}
            if was:
                params["was"] = was
            if wo:
                params["wo"] = wo
            if umkreis:
                params["umkreis"] = umkreis
            if arbeitszeit:
                params["arbeitszeit"] = arbeitszeit
            if veroeffentlichtseit:
                params["veroeffentlichtseit"] = veroeffentlichtseit
            data = self._get("jobs", params)
            offers = data.get("stellenangebote", [])
            if offers is None:
                offers = []
            if not isinstance(offers, list):
                raise JobsucheResponseError(
                    "Unerwartetes Antwortformat von der Jobsuche-API: "
                    "'stellenangebote' muss eine Liste sein."
                )
            if not offers:
                break
            added = False
            for offer in offers:
                if not isinstance(offer, dict):
                    raise JobsucheResponseError(
                        "Unerwartetes Antwortformat von der Jobsuche-API: "
                        "ein Stellenangebot ist kein JSON-Objekt."
                    )
                refnr = offer.get("refnr")
                if refnr is not None and not isinstance(refnr, str):
                    raise JobsucheResponseError(
                        "Unerwartetes Antwortformat von der Jobsuche-API: "
                        "eine Referenznummer ist keine Zeichenkette."
                    )
                if refnr and refnr not in seen:
                    seen.add(refnr)
                    results.append(offer)
                    added = True
            if len(offers) < size or not added:
                break
            page += 1
        return results[:max_results]

    def job_details(self, refnr: str) -> dict[str, Any]:
        """Volltext-Details (inkl. Stellenbeschreibung) zu einer Referenznummer."""
        return self._get(f"jobdetails/{encode_refnr(refnr)}")
