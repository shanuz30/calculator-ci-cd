"""JD-Match-Bewertung: Stellenbeschreibung gegen das Kandidatenprofil.

Heuristik, keine exakte Wissenschaft — Prozentwerte sind bewusst als "≈"
zu lesen. Bewertet werden nur Anforderungs-Checks, deren Schlüsselwörter in
der Anzeige tatsächlich vorkommen ("aktive" Checks); jeder Check trägt mit
seiner Abdeckung (voll=1.0 / teilweise=0.5 / fehlt=0.0) gewichtet bei.
"""

import json
import math
import re
from pathlib import Path
from typing import Any

DEFAULT_PROFILE_PATH = Path(__file__).parent / "candidate_profile.json"

COVERAGE_VALUE = {"voll": 1.0, "teilweise": 0.5, "fehlt": 0.0}
COVERAGE_SYMBOL = {"voll": "✅ voll", "teilweise": "⚠️ teilweise", "fehlt": "❌ fehlt"}

WERKSTUDENT_RE = re.compile(r"werkstudent|working\s*student|werkstudierende", re.IGNORECASE)
AUSSCHLUSS_TITEL_RE = re.compile(r"\bausbildung\b|\bpraktikum\b|\bpraktikant|\bduales?\s+studium", re.IGNORECASE)
# Führungs-/Senior-Rollen passen nicht zu Berufseinstieg nach dem Studium
SENIOR_TITEL_RE = re.compile(r"senior|principal|head\s+of|leiter|leitung|führungskraft|geschäftsführ", re.IGNORECASE)

_WORDCHARS = "a-z0-9äöüß"


def load_profile(path: str | Path | None = None) -> dict[str, Any]:
    profile_path = Path(path) if path else DEFAULT_PROFILE_PATH
    try:
        with open(profile_path, encoding="utf-8") as fh:
            profile = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid candidate profile JSON in {profile_path}") from exc

    if not isinstance(profile, dict):
        raise ValueError("Candidate profile must be a JSON object")
    candidate = profile.get("candidate")
    if not isinstance(candidate, dict) or any(
        not isinstance(candidate.get(field), str)
        for field in ("degree", "experience", "skills_summary", "languages")
    ):
        raise ValueError("Candidate profile must include the candidate summary fields")
    searches = profile.get("searches")
    if not isinstance(searches, dict) or any(
        not isinstance(searches.get(mode), list)
        or not all(isinstance(term, str) and term for term in searches[mode])
        for mode in ("werkstudent", "vollzeit")
    ):
        raise ValueError("Candidate profile searches must be lists of non-empty terms")
    prescreen = profile.get("title_prescreen")
    if not isinstance(prescreen, dict) or any(
        not isinstance(prescreen.get(kind), list)
        or not all(isinstance(term, str) and term for term in prescreen[kind])
        for kind in ("positive", "negative")
    ):
        raise ValueError("Candidate profile title_prescreen must contain keyword lists")
    min_domain_checks = profile.get("min_domain_checks", 2)
    if (
        not isinstance(min_domain_checks, int)
        or isinstance(min_domain_checks, bool)
        or min_domain_checks < 1
    ):
        raise ValueError("min_domain_checks must be a positive integer")
    checks = profile.get("requirement_checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("Candidate profile must define requirement_checks")
    for index, check in enumerate(checks):
        if not isinstance(check, dict):
            raise ValueError(f"Requirement check {index} must be an object")
        weight = check.get("weight")
        if (
            not isinstance(weight, (int, float))
            or isinstance(weight, bool)
            or not math.isfinite(weight)
            or weight <= 0
        ):
            raise ValueError(f"Requirement check {index} must have a positive finite weight")
        if check.get("coverage") not in COVERAGE_VALUE:
            raise ValueError(f"Requirement check {index} has an invalid coverage value")
        keywords = check.get("jd_keywords")
        if not isinstance(keywords, list) or not all(
            isinstance(keyword, str) and keyword for keyword in keywords
        ):
            raise ValueError(f"Requirement check {index} must have a keyword list")
        if not isinstance(check.get("label"), str) or not isinstance(check.get("evidence"), str):
            raise ValueError(f"Requirement check {index} must define label and evidence")
    return profile


def keyword_in_text(keyword: str, text_lower: str) -> bool:
    """Schlüsselwort-Suche: kurze Wörter (≤ 3 Zeichen, z. B. KI, AI, REM, SPS)
    nur an Wortgrenzen, längere als Teilstring (deckt deutsche Komposita ab,
    z. B. 'entwickl' → 'Softwareentwicklung')."""
    kw = keyword.lower()
    if len(kw) <= 3:
        return re.search(
            rf"(?<![{_WORDCHARS}]){re.escape(kw)}(?![{_WORDCHARS}])", text_lower
        ) is not None
    return kw in text_lower


def is_werkstudent(text: str | None) -> bool:
    return WERKSTUDENT_RE.search(text or "") is not None


def is_ausbildung_or_praktikum(title: str | None) -> bool:
    return AUSSCHLUSS_TITEL_RE.search(title or "") is not None


def is_senior_role(title: str | None) -> bool:
    return SENIOR_TITEL_RE.search(title or "") is not None


def title_prescreen(
    title: str | None, beruf: str | None, profile: dict[str, Any]
) -> tuple[bool, str]:
    """Grobe Titel-Vorauswahl vor dem (teuren) Abruf der Stellen-Details.

    Rückgabe (ok, grund): Negativ-Treffer ohne gleichzeitigen Positiv-Treffer
    lehnen ab; sonst ist mindestens ein Positiv-Schlüsselwort nötig.
    """
    text = f"{title or ''} {beruf or ''}".lower()
    screen = profile["title_prescreen"]
    positive_hit = any(keyword_in_text(kw, text) for kw in screen["positive"])
    negative_hits = [kw for kw in screen["negative"] if keyword_in_text(kw, text)]
    if negative_hits and not positive_hit:
        return False, f"Titel außerhalb der Zieldomäne ({negative_hits[0]})"
    if not positive_hit:
        return False, "Titel ohne Bezug zur Zieldomäne"
    return True, ""


def score_job(jd_text: str | None, profile: dict[str, Any]) -> dict[str, Any]:
    """Bewertet einen JD-Volltext. Rückgabe-Dict:

    percent      – gerundeter Match in %, None wenn zu wenig Domänen-Signal
    active       – Liste aktiver Checks (label, coverage, evidence, hits)
    domain_hits  – Anzahl aktiver Checks mit domain=true
    in_domain    – genug fachliches Signal für eine belastbare Bewertung?
    """
    text_lower = (jd_text or "").lower()
    active = []
    for check in profile["requirement_checks"]:
        hits = [kw for kw in check["jd_keywords"] if keyword_in_text(kw, text_lower)]
        if hits:
            active.append({
                "label": check["label"],
                "coverage": check["coverage"],
                "evidence": check["evidence"],
                "weight": check["weight"],
                "domain": check.get("domain", False),
                "hits": hits,
            })
    domain_hits = sum(1 for c in active if c["domain"])
    in_domain = domain_hits >= profile.get("min_domain_checks", 2)
    percent = None
    if active:
        total = sum(c["weight"] for c in active)
        covered = sum(c["weight"] * COVERAGE_VALUE[c["coverage"]] for c in active)
        percent = round(100 * covered / total)
    return {
        "percent": percent,
        "active": active,
        "domain_hits": domain_hits,
        "in_domain": in_domain,
    }
