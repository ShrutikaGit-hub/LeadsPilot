"""Keyword filter that sets hiring posts aside before LinkedIn leads are processed.

noise_status is "pending" on newly collected leads, then "clean" or "noise".
A lead moved out of noise by a user is "released" and is never filtered again.
Leads collected before this filter existed have no status and are left alone.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, timezone

from ..db import linkedin_leads

logger = logging.getLogger("leadpilot.linkedin.noise")

PENDING, CLEAN, NOISE, RELEASED = "pending", "clean", "noise", "released"

# General hiring wording. Ignored when the opening of the post asks for an agency.
HIRING_KEYWORDS = (
    "hiring", "now hiring", "hiring now", "we are hiring", "we're hiring", "hiring alert", "urgent hiring",
    "looking to hire", "want to hire", "need to hire", "planning to hire",
    "join our team", "join our growing team", "join my team", "be a part of our team", "be part of our team",
    "we're recruiting", "we are recruiting", "now recruiting", "actively recruiting",
    "apply now", "apply here", "how to apply", "interested candidates",
    "job opportunity", "job opportunities", "job description", "job title", "open role", "open roles",
    "notice period", "salary", "internship", "internships", "interns", "vacancy", "vacancies",
)

# Wording specific to employment. Always treated as noise.
JOB_KEYWORDS = (
    "job opening", "job openings", "job alert", "job vacancy", "job vacancies",
    "job type", "job location", "job role", "employment type", "open position", "open positions",
    "multiple openings", "immediate opening", "immediate openings", "current openings",
    "full time role", "full time position", "full time job", "full time opportunity",
    "part time role", "part time position", "part time job", "permanent position", "permanent role",
    "walk in interview", "walk in drive", "recruitment drive",
    "hiring drive", "immediate joiner", "immediate joiners",
    "ctc", "lpa", "stipend", "pay scale",
    "your resume", "updated resume", "resumes", "résumé", "your cv", "updated cv", "cvs", "curriculum vitae",
    "shortlisted candidates", "suitable candidates", "eligible candidates", "qualified candidates",
    "open to work", "opentowork", "looking for a job", "looking for job", "job seeker", "job seekers",
    "nowhiring", "wearehiring", "hiringnow", "jobalert", "jobopening", "jobopenings",
)

# Posts asking for an agency often say "hiring" too.
AGENCY_RE = re.compile(
    r"\b(?:agenc(?:y|ies)|vendors?|service providers?|rfp|"
    r"(?:design|creative|marketing|development|tech|technology|digital|production|seo|branding|growth|"
    r"implementation|service|media|advertising|pr|it|software|ai|content) partners?|"
    r"(?:development|software|it|marketing) (?:company|companies|firm|firms))\b"
)
# "We are a digital agency and we're hiring" is still a job post.
SELF_AGENCY_RE = re.compile(
    r"\b(?:we are|we're|i run|i own|our|at our|join our|as an?)\s+(?:an?\s+)?(?:[\w&]+\s+){0,4}agenc(?:y|ies)\b"
    r"|\bagency experience\b|\bagency background\b|\bagency side\b|\b(?:recruitment|staffing|hiring) agenc(?:y|ies)\b"
)
OPENING_CHARS = 300


def _compile(keywords):
    return [(k, re.compile(r"(?<!\w)" + r"[\s-]+".join(map(re.escape, k.split())) + r"(?!\w)")) for k in keywords]


_HIRING = _compile(HIRING_KEYWORDS)
_JOBS = _compile(JOB_KEYWORDS)


def _normalize(text: str) -> str:
    # NFKC turns the bold and italic letters common on LinkedIn into plain ones.
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = re.sub(r"[’‘`´]", "'", text)
    text = re.sub(r"[\u200b-\u200d\ufeff]", "", text)
    text = re.sub(r"\b(we|i|they)\s*(?:'re|'m|are|am)\s+#", r"\1 are ", text)
    text = re.sub(r"https?://\S+|\S+@\S+", " ", text)
    return " ".join(text.split())


def match_keywords(text: str) -> list[str]:
    """Return the hiring keywords that make this post noise, or [] when it is not."""
    body = _normalize(text)
    if not body:
        return []
    jobs = [k for k, rx in _JOBS if rx.search(body)]
    hiring = [k for k, rx in _HIRING if rx.search(body)]
    if not jobs and AGENCY_RE.search(SELF_AGENCY_RE.sub(" ", body[:OPENING_CHARS])):
        return []
    found = hiring + jobs
    return [k for k in found if not any(k != other and re.search(rf"(?<!\w){re.escape(k)}(?!\w)", other) for other in found)][:6]


def filter_campaign_noise(campaign_id) -> int:
    """Check newly collected leads and move hiring posts to noise."""
    moved = 0
    query = {"campaign_id": campaign_id, "duplicate_of": None, "noise_status": PENDING}
    for lead in linkedin_leads.find(query, {"post.content": 1, "relevance": 1}):
        keywords = [] if lead.get("relevance") else match_keywords((lead.get("post") or {}).get("content"))
        fields = {"noise_status": NOISE if keywords else CLEAN, "noise_checked_at": datetime.now(timezone.utc)}
        if keywords:
            fields["noise_keywords"] = keywords
        result = linkedin_leads.update_one({"_id": lead["_id"], "noise_status": PENDING}, {"$set": fields})
        moved += bool(keywords and result.modified_count)
    if moved:
        logger.info("LinkedIn campaign %s moved %d hiring posts to noise", campaign_id, moved)
    return moved


def release_lead(lead_id) -> bool:
    now = datetime.now(timezone.utc)
    result = linkedin_leads.update_one({"_id": lead_id, "noise_status": NOISE}, {"$set": {
        "noise_status": RELEASED, "relevance": "relevant", "noise_released_at": now, "updated_at": now,
    }})
    return bool(result.modified_count)


def restore_lead(lead_id):
    linkedin_leads.update_one({"_id": lead_id, "noise_status": RELEASED}, {
        "$set": {"noise_status": NOISE, "relevance": ""}, "$unset": {"noise_released_at": ""},
    })
