"""
Python-based job filter and classifier.
Applies the same rules as the LLM agents but via deterministic keyword matching.
Much faster and cheaper than spawning LLM agents for 700+ jobs.
"""
from __future__ import annotations
import html as _html_module
import json
import re
from pathlib import Path
from typing import Optional

import yaml

# ─── Candidate profile (personal, gitignored) ──────────────────────────────────
# Loads config/candidate_profile.yaml. If it's missing (fresh clone that hasn't
# run `cp config/candidate_profile.example.yaml config/candidate_profile.yaml`
# yet), fall back to the same defaults documented in the example template so
# the pipeline still runs — see README.md for the full setup guide.
_CONFIG_DIR = Path(__file__).parent.parent / "config"
_PROFILE_PATH = _CONFIG_DIR / "candidate_profile.yaml"
_PROFILE_DEFAULTS = {"max_exp_years": 3, "min_salary_lpa": 16}

try:
    with open(_PROFILE_PATH) as _f:
        _profile = yaml.safe_load(_f) or {}
except FileNotFoundError:
    _profile = {}

MAX_EXP_YEARS: int = int(_profile.get("max_exp_years") or _PROFILE_DEFAULTS["max_exp_years"])
MIN_SALARY_LPA: float = float(_profile.get("min_salary_lpa") or _PROFILE_DEFAULTS["min_salary_lpa"])


def _clean_jd(text: str) -> str:
    """Unescape HTML entities and strip HTML tags from JD text."""
    if not text:
        return ""
    text = _html_module.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html_module.unescape(text)  # double-unescape for nested entities
    return re.sub(r"\s+", " ", text).strip()


# ─── IT Services Hard Block ───────────────────────────────────────────────────
IT_SERVICES_BLOCKLIST = {
    "tata consultancy services", "tata consultancy", "infosys", "wipro",
    "capgemini", "accenture", "hcl technologies", "hcl tech", "hcltech",
    "cognizant", "tech mahindra", "mphasis", "hexaware", "coforge",
    "birlasoft", "zensar technologies", "zensar", "kpit technologies", "kpit",
    "ltimindtree", "lti mindtree", "persistent systems", "ust global",
    "virtusa", "movate", "css corp", "proxify",
    "workstaff360", "remote va", "black canyon consulting", "aguru",
    "niit technologies", "brillio",
}
# Shorter acronyms require exact word-boundary match to avoid false positives
IT_SERVICES_ACRONYMS = {"tcs", "hcl", "ust", "cgi"}  # only match as whole words

# Staffing/body-shop keywords in company name
STAFFING_KEYWORDS = {
    "staffing", "recruitment", "outsourcing", "bpo", "kpo", "rpo",
    "consultancy", "consulting group", "it services", "tech services",
    "talent solutions", "body shop", "infotech", "info tech",
}

# ─── Role keywords ─────────────────────────────────────────────────────────────
FRONTEND_SIGNALS = {
    "react", "reactjs", "react.js", "redux", "next.js", "nextjs",
    "frontend developer", "frontend engineer", "front-end developer", "front-end engineer",
    "ui developer", "ui engineer", "react developer", "react engineer",
    "react native",  # borderline but include
}
BACKEND_SIGNALS = {
    "node.js", "nodejs", "node", "express.js", "express", "fastify",
    "nestjs", "nest.js", "hapi", "koa",
    "backend developer", "backend engineer", "back-end developer", "api developer",
}
FULLSTACK_SIGNALS = {
    "mern", "full stack", "fullstack", "full-stack",
    "full stack developer", "fullstack developer", "mern stack",
}
JS_GENERAL = {
    "javascript", "js developer", "js engineer",
}

# Stack that means WRONG stack — unconditional reject per project rule
# ("Fullstack: must require React + Node.js together. If backend is Java/Python/Go = reject.")
WRONG_STACK = {
    "angular", "django", "flask", "fastapi", "spring boot", "spring mvc",
    ".net developer", "c# developer", "asp.net", "java developer", "java backend",
    "ruby on rails", "rails developer", "php developer", "laravel", "symfony",
    "golang developer", "go developer", "spring framework", "java/spring",
    "java, spring", "java and spring",
    "ms dynamics", "microsoft dynamics", "dynamics ax", "dynamics 365",
    "dynamics crm", "x++", "abap", "sap developer", "salesforce developer",
    "apex developer",
}
# Word-boundary regexes for stacks whose plain-substring form collides with
# JS terms (java/javascript) or whose JD phrasing varies (hyphens, abbreviations)
WRONG_STACK_REGEX = [
    r"\bjava\b(?!script)",
    r"\bphp\b",
    r"\bruby[\s\-]?on[\s\-]?rails\b", r"\bror\b",
    r"\bwordpress\b", r"\bdrupal\b", r"\bmagento\b",
    r"\bpower\s*platform\b", r"\bpower\s*apps\b", r"\bpower\s*automate\b",
    r"\bkotlin\b", r"\bswift\b(?!\s*ui)",  # Swift alone (not "SwiftUI" false-positive guard is minimal)
    r"\bflutter\b", r"\bdart\b",
]

# ─── Experience patterns ───────────────────────────────────────────────────────
# Any number ≥ 4 in "X+ years" / "X-Y years" context = reject.
# We also exclude obvious company-age contexts ("50+ years in business", "founded 10 years ago").
# Reject threshold = MAX_EXP_YEARS + 1 (loaded from config/candidate_profile.yaml).
# e.g. cap=3 → reject "4+ years"; cap=5 → reject "6+ years".
_EXP_REJECT_FLOOR = MAX_EXP_YEARS + 1
_DIGIT_CLASS = f"[{_EXP_REJECT_FLOOR}-9]" if _EXP_REJECT_FLOOR <= 9 else r"\d"

EXP_OVER_3_PATTERNS = [
    # "X+ years" — standalone, any number over the cap (most common JD format)
    rf"\b({_DIGIT_CLASS}|\d{{2,}})\+\s*(?:years?|yrs?)\b(?!\s*(?:ago|old|in\s+business|of\s+(?:operation|service|history|company)))",
    # "X-Y years" range where X is over the cap (e.g. "5-7 years", "4-6 years")
    rf"\b({_DIGIT_CLASS}|\d{{2,}})\s*[-–]\s*\d+\s*(?:years?|yrs?)\b",
    # "X years of experience" without + (exact number stated as requirement)
    rf"\b({_DIGIT_CLASS}|\d{{2,}})\s+(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp\.?|professional\s+experience|work\s+experience)\b",
    # "minimum X years" / "at least X years"
    rf"(?:minimum|at\s+least)\s+({_DIGIT_CLASS}|\d{{2,}})\s*(?:years?|yrs?)",
    # "Staff", "Principal" engineering titles → definitively senior
    r"\b(?:staff|principal)\s+(?:software|frontend|backend|fullstack|full.?stack|engineer|developer)",
    r"\b(?:engineering\s+manager|head\s+of\s+engineering|vp\s+of\s+engineering|director\s+of\s+engineering)\b",
]

# ─── Seniority mismatch (title-only check) ─────────────────────────────────────
# Driven by config/candidate_profile.yaml's max_exp_years. These titles read as too senior
# regardless of whether the JD body states an explicit year number.
SENIORITY_MISMATCH_PATTERNS = [
    r"\bsenior\b", r"\bsr\.?\b",  # "Sr.", "(Sr.)", "Sr" as standalone token — shorthand for senior
    r"\bstaff\b", r"\bprincipal\b",
    r"\blead\b",                                    # Tech Lead, Team Lead, Lead Engineer, Lead Developer
    # SDE/SWE/SE/Engineer/Developer numbered II and above (SDE 1 / SDE I / SDE-1 is fine)
    r"\b(?:sde|swe|se)[\s\-]*(?:ii|iii|iv|v|[2-9])\b",
    r"\b(?:software\s+)?(?:engineer|developer)[\s\-]*(?:ii|iii|iv|v|[2-9])\b",
]

# ─── Location: WHITELIST approach ─────────────────────────────────────────────
# RULE: Only India-based OR genuine worldwide-remote roles are acceptable.
# Any specific non-India location (Singapore, Tokyo, London, etc.) = reject.

# Keywords that CONFIRM India-accessibility when found in location string
INDIA_ACCESSIBLE_KEYWORDS = {
    # India cities/country
    "india", "bangalore", "bengaluru", "hyderabad", "mumbai", "delhi", "new delhi",
    "pune", "chennai", "noida", "gurugram", "gurgaon", "kolkata", "ahmedabad",
    "chandigarh", "kochi", "jaipur", "coimbatore", "nagpur", "indore", "bhopal",
    "thane", "navi mumbai", "navi-mumbai", "vashi", "surat", "vadodara", "mysuru",
    "mysore", "vizag", "visakhapatnam", "trivandrum", "thiruvananthapuram",
    "mangalore", "hubli", "belgaum", "nashik", "aurangabad",
    # Remote / worldwide signals (genuine worldwide, no country restriction)
    "remote", "worldwide", "global", "anywhere", "distributed",
    "work from anywhere", "fully remote", "remote-first", "remote first",
    "remote friendly", "remote / various",
    # Broad Asia-Pacific region (includes India explicitly or implicitly)
    "apac", "asia pacific", "asia-pacific", "south asia",
}

# Location strings that are ambiguous enough to give benefit of the doubt
LOCATION_BENEFIT_OF_DOUBT = {
    "n/a", "tbd", "various", "flexible", "not specified",
    "engineering", "multiple locations", "",
    # Common HackerNews extraction artifacts (role types or work types, not locations)
    "fulltime", "full-time", "full time", "part-time", "contract", "intern",
    "frontend", "backend", "fullstack", "full stack", "javascript", "typescript",
    "python", "java", "node.js", "nodejs", "react", "software engineer", "developer",
    "engineer", "senior", "junior", "mid-level", "staff",
    "open to all", "open", "anywhere", "see jd",
    # Standalone work-mode tags (no city implied)
    "hybrid", "hybrid remote", "remote or hybrid",
}

# Patterns for checking the location field — any match = NOT open to India
LOCATION_NOT_OK_PATTERNS = [
    # "Remote US / Canada / UK / EU / Australia / LatAm / Mexico"
    r"\bremote[\s:(-]*(?:in\s+the\s+)?(?:united states?|u\.s\.?|usa?)\b",
    r"\bremote[\s:(-]*(?:in\s+the\s+)?canada\b",
    r"\bremote[\s:(-]*(?:in\s+)?(?:uk|u\.k\.|united kingdom|germany|france|europe|eu|latam|latin america|australia)\b",
    r"\bremote[\s:(-]*mexico\b",
    r"\bremote[\s:(-]*(?:in\s+the\s+)?(?:singapore|japan|south\s+korea|taiwan|china|hong\s+kong)\b",
    # "X only" patterns
    r"\busa?\s+only\b", r"\bcanada\s+only\b", r"\buk\s+only\b",
    r"\beurope\s+only\b", r"\blatam\s+only\b", r"\bamericas\s+only\b",
    # "Work from anywhere (Europe)" / "Remote (Europe)" — Europe-restricted despite "anywhere"
    r"\(europe\)", r"\bremote\s*[\-–]\s*europe\b", r"\banywhere\s*\(europe\)",
    # US as standalone or combined
    r"^(?:united states?|u\.s\.?|usa?)(?:\s*[&+,/]\s*canada)?$",
    r"\bunited states?\s*[&+]\s*canada\b",
    r"^us\s*[-–]\s*remote$", r"^us\s+remote$", r"^us$",
    # US cities (onsite)
    r"\b(?:san francisco|new york|seattle|austin|boston|chicago|denver|atlanta|los angeles|bay area|new york city|silicon valley|palo alto|menlo park|san jose|sf\s+office|brooklyn|portland|las vegas|miami|dallas|houston|phoenix|san diego)\b",
    # Canada cities
    r"^canada$", r"\b(?:toronto|vancouver|montreal|calgary|ottawa|edmonton|winnipeg)\b",
    # Europe cities/countries
    r"\b(?:london|paris|berlin|munich|amsterdam|dublin|barcelona|madrid|stockholm|oslo|helsinki|copenhagen|zurich|geneva|brussels|lisbon|vienna|warsaw|prague|budapest|rome|milan|prague|krakow|bucharest|sofia|zagreb)\b",
    r"^(?:europe|germany|france|uk|united kingdom|ireland|spain|netherlands|sweden|norway|finland|denmark|switzerland|belgium|portugal|austria|poland|czech republic|hungary|romania|italy)$",
    # Non-India Asia
    r"\b(?:singapore|tokyo|osaka|seoul|taipei|hong kong|beijing|shanghai|shenzhen|jakarta|manila|kuala lumpur|bangkok|ho chi minh|hanoi|seoul|korea|japan|taiwan|china|indonesia|philippines|malaysia|thailand|vietnam)\b",
    # LatAm
    r"^(?:argentina|brazil|mexico|colombia|chile|peru|uruguay|bolivia)$",
    r"\bmexico\s+city\b",
    r"\b(?:argentina|brazil|mexico|colombia)\s+remote\b",
    # Australia/NZ
    r"\b(?:sydney|melbourne|perth|brisbane|auckland|wellington|canberra)\b",
    r"^(?:australia|new zealand)$",
    # Middle East (onsite only, no remote to India usually)
    r"\b(?:dubai|abu dhabi|riyadh|doha|kuwait|bahrain|muscat)\b",
    # Africa
    r"\b(?:nairobi|lagos|cape town|johannesburg|accra)\b",
]

# Patterns for checking JD text — stricter, only explicit restriction phrases
# (avoid false-positives from "our HQ is in San Francisco" in a remote JD)
JD_RESTRICT_PATTERNS = [
    r"\bremote[\s:(-]*(?:in\s+the\s+)?(?:united states?|u\.s\.?|usa?)\b",
    r"\busa?\s+only\b",
    r"\bcanada\s+only\b",
    r"\buk\s+only\b",
    r"\beurope\s+only\b",
    r"\blatam\s+only\b",
    r"\bamericas\s+only\b",
    r"\bmust\s+(?:be\s+)?(?:reside|live|located?|work(?:ing)?)\s+in\s+(?:the\s+)?(?:united states?|usa?|u\.s\.?)\b",
    r"\bauthorized\s+to\s+work\s+in\s+the\s+(?:u\.s\.|us|united states)\b",
    r"\beligible\s+to\s+work\s+in\s+the\s+(?:u\.s\.|us|united states)\b",
    r"\bu\.s\.\s+(?:work\s+)?authorization\s+required\b",
    r"\bopen\s+to\s+(?:us|united\s+states)\s+candidates\s+only\b",
]

# Keep backward-compat alias so existing code in _check_location still works
INDIA_NOT_OK_PATTERNS = LOCATION_NOT_OK_PATTERNS

# ─── Apply URL: aggregator check ───────────────────────────────────────────────
AGGREGATOR_DOMAINS = {
    "remoteok.com", "weworkremotely.com", "remotive.com", "remotive.io",
    "arc.dev", "himalayas.app", "wellfound.com", "workingnomads.com",
    "4dayweek.io", "jobspresso.co", "nodesk.co", "cryptojobslist.com",
    "join.com",
}

# ─── Salary filter ─────────────────────────────────────────────────────────────
SALARY_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*(?:lpa|l|lakhs?|lakh)", re.IGNORECASE)
# "INR 300k-500k/yr" / "₹300k - ₹500k" style — k-notation, convert to lakhs (1 lakh = 100k)
SALARY_K_PATTERN = re.compile(r"(?:inr|₹|rs\.?)?\s*(\d+(?:\.\d+)?)\s*k\b", re.IGNORECASE)


# Self-description phrases companies use in their own JD boilerplate that
# reveal a client-services/staffing business model (not a product company)
IT_SERVICES_JD_PATTERNS = [
    r"\bdigital\s+(?:technology|engineering)\s+service\s+provider\b",
    r"\btechnology\s+(?:consulting|services)\s+(?:company|firm|provider)\b",
    r"\bit\s+consulting\s+(?:company|firm|services)\b",
    r"\bpartner\s+of\s+choice\s+for\s+(?:many\s+)?fortune\s+\d+\s+companies\b",
    r"\bconsultants?\s+(?:placed|deployed|working)\s+at\s+client\s+sites?\b",
    r"\bstaff\s+augmentation\b",
    r"\btransformation\s+partner\b",
    r"\bhelp(?:s|ing)?\s+enterprises\s+(?:deliver|achieve|navigate)\b",
    r"\bmeet(?:ing)?\s+our\s+client'?s?\s+needs\b",
    r"\bend-to-end\s+(?:ai|digital|technology)\s+transformation\s+partner\b",
]


def _is_it_services(company: str, jd_text: str = "") -> Optional[str]:
    company_lower = company.lower().strip()
    # Skip company names that are clearly job descriptions (HN extraction artifacts)
    if len(company_lower) > 100:
        return None
    for blocked in IT_SERVICES_BLOCKLIST:
        if blocked in company_lower:
            return f"IT services blocked: {company}"
    # Acronyms: word-boundary only
    for acronym in IT_SERVICES_ACRONYMS:
        if re.search(rf"\b{re.escape(acronym)}\b", company_lower):
            return f"IT services blocked: {company}"
    for kw in STAFFING_KEYWORDS:
        if kw in company_lower:
            return f"Staffing/consultancy blocked: {company}"
    jd_lower = (jd_text or "").lower()[:1500]
    for pat in IT_SERVICES_JD_PATTERNS:
        if re.search(pat, jd_lower, re.IGNORECASE):
            return f"IT services blocked (JD self-description): {company}"
    return None


def _classify_role(title: str, jd_text: str) -> str:
    """Return role_type based on title and JD keywords."""
    t = title.lower()
    j = jd_text.lower()[:4000]
    combined = f"{t} {j}"

    # Wrong stack check — unconditional. A JD that pairs React with a
    # Java/Python/Go/.NET/Ruby/PHP backend is NOT MERN/JS fullstack, even
    # though React itself is a JS frontend signal — reject regardless.
    wrong = any(kw in combined for kw in WRONG_STACK) or any(
        re.search(pat, combined) for pat in WRONG_STACK_REGEX
    )
    if wrong:
        return "wrong_stack"

    # Fullstack first (most specific)
    if any(kw in combined for kw in FULLSTACK_SIGNALS):
        return "fullstack"

    # Frontend
    frontend_score = sum(1 for kw in FRONTEND_SIGNALS if kw in combined)
    backend_score = sum(1 for kw in BACKEND_SIGNALS if kw in combined)

    if frontend_score > 0 and backend_score == 0:
        return "frontend"
    if backend_score > 0 and frontend_score == 0:
        return "backend"
    if frontend_score > 0 and backend_score > 0:
        return "fullstack"

    # JavaScript general
    if any(kw in combined for kw in JS_GENERAL):
        return "general-sde"

    # SDE/Software Engineer with unclear stack
    if any(t_sig in t for t_sig in ["software engineer", "sde", "developer", "engineer"]):
        return "general-sde"

    return "general-sde"


def _check_experience(jd_text: str, title: str) -> Optional[str]:
    """Return rejection reason if exp > 3 years, else None."""
    text = f"{title} {jd_text}".lower()[:6000]

    # Check > 3yr FIRST — if explicitly required, reject immediately.
    # EXP_OK patterns are NOT an override: a JD that says "5 years of experience
    # required" is not suitable even if it also mentions "1-2 years for X skill".
    for pat in EXP_OVER_3_PATTERNS:
        if re.search(pat, text, re.IGNORECASE):
            return "exp > 3yr"

    return None  # No explicit > 3yr requirement → accept (benefit of the doubt)


INDIA_CITY_KEYWORDS = {
    "india", "bangalore", "bengaluru", "hyderabad", "mumbai", "delhi", "new delhi",
    "pune", "chennai", "noida", "gurugram", "gurgaon", "kolkata", "ahmedabad",
    "chandigarh", "kochi", "jaipur", "coimbatore", "nagpur", "indore", "bhopal",
    "thane", "navi mumbai", "vashi", "surat", "vadodara", "mysuru", "mysore",
    "vizag", "visakhapatnam", "trivandrum", "thiruvananthapuram", "mangalore",
    "hubli", "belgaum", "nashik", "aurangabad",
}


TITLE_RESTRICT_PATTERNS = [
    r"\b(?:us|usa|u\.s\.?|united states|uk|u\.k\.?|canada|europe|eu)[\s\-]*only\b",
    r"\bonly[\s\-]*(?:us|usa|u\.s\.?|united states|uk|canada)\b",
    r"\bremote[\s\-\(]*(?:us|usa|u\.s\.?|united states|uk|canada)\b",
    r"-\s*(?:us|usa|u\.s\.?|united states|uk|canada)\s*(?:remote)?\s*$",
]


def _check_location(location: str, jd_text: str, title: str = "") -> Optional[str]:
    """
    Whitelist approach: only India or genuine worldwide-remote roles pass.
    Specific non-India locations (Singapore, Tokyo, London, etc.) are rejected.
    """
    loc = (location or "").lower().strip()

    # Step -1: an explicit country restriction stated right in the TITLE
    # (e.g. "... - USA Only (100% Remote)") overrides a vague/wrong location field.
    title_lower = (title or "").lower()
    for pat in TITLE_RESTRICT_PATTERNS:
        if re.search(pat, title_lower, re.IGNORECASE):
            return f"title restricts location: {title}"

    # Empty / benefit-of-doubt locations → check JD only
    if not loc or loc in LOCATION_BENEFIT_OF_DOUBT:
        jd_lower = jd_text.lower()[:1000]
        for pat in JD_RESTRICT_PATTERNS:
            if re.search(pat, jd_lower, re.IGNORECASE):
                return "JD restricts to non-India region"
        return None

    # Step 0 (priority): if ANY India city is present, accept immediately.
    # This handles "Remote (Dubai, San Francisco, Delhi)" where India is listed among
    # multiple cities — India presence = accessible regardless of other cities.
    jd_lower = jd_text.lower()[:1000]
    for kw in INDIA_CITY_KEYWORDS:
        if kw in loc:
            for pat in JD_RESTRICT_PATTERNS:
                if re.search(pat, jd_lower, re.IGNORECASE):
                    return "JD restricts to non-India region"
            return None

    # Step 1: explicit NOT_OK patterns (US-remote, EU cities, non-India Asia, etc.)
    for pat in LOCATION_NOT_OK_PATTERNS:
        if re.search(pat, loc, re.IGNORECASE):
            return f"not open to India: {location}"

    # Step 2: bare "onsite" without an India city = reject
    if re.search(r"\bonsite\b", loc):
        if not any(kw in loc for kw in INDIA_ACCESSIBLE_KEYWORDS):
            return f"onsite — not India: {location}"

    # Step 3: whitelist — if ANY India-accessible keyword is present, accept
    for kw in INDIA_ACCESSIBLE_KEYWORDS:
        if kw in loc:
            for pat in JD_RESTRICT_PATTERNS:
                if re.search(pat, jd_lower, re.IGNORECASE):
                    return "JD restricts to non-India region"
            return None

    # Step 4: location is specific but not in our India-accessible list → reject
    return f"specific non-India location: {location}"


def _check_apply_url(apply_url: str) -> Optional[str]:
    """Return rejection reason if apply_url is aggregator."""
    if not apply_url:
        return "no apply URL"
    url_lower = apply_url.lower()
    for domain in AGGREGATOR_DOMAINS:
        if domain in url_lower:
            return f"aggregator URL — employer URL required"
    return None


def _check_salary(salary_range: Optional[str], location: str) -> Optional[str]:
    """Return rejection reason if India role with salary < MIN_SALARY_LPA."""
    if not salary_range:
        return None  # No salary stated → accept
    loc_lower = location.lower()
    is_india = any(city in loc_lower for city in INDIA_CITY_KEYWORDS)
    if not is_india:
        return None  # Non-India or remote USD → no floor

    # Use the MAX value in the range — reject only if the ceiling is below the floor
    vals = [float(v) for v in SALARY_PATTERN.findall(salary_range)]
    # Also catch "INR 300k-500k/yr" style k-notation (1 lakh = 100k)
    k_vals = [float(v) / 100 for v in SALARY_K_PATTERN.findall(salary_range)]
    vals = vals + k_vals
    if vals and max(vals) < MIN_SALARY_LPA:
        return f"salary below {MIN_SALARY_LPA:g} LPA: {salary_range}"
    return None


def _score_job(job: dict, role_type: str) -> int:
    """Score 1-10 for sorting."""
    score = 5
    title_lower = job.get("title", "").lower()
    jd = job.get("jd_text", "").lower()
    loc = job.get("location", "").lower()

    # Boost: strong title signals
    if any(kw in title_lower for kw in ["react", "mern", "node.js", "frontend", "fullstack", "full stack"]):
        score += 1

    # Boost: experience ≤ 2yr explicitly stated
    if re.search(r"\b(?:0\s*[-–]\s*[1-2]|1\s*[-–]\s*2|entry.level|junior|fresher|new.?grad)\s*(?:years?|yrs?|$)", jd, re.IGNORECASE):
        score += 1

    # Boost: India location
    if any(city in loc for city in ["india", "bangalore", "hyderabad", "remote"]):
        score += 1

    # Boost: startup ATS (likely product company)
    apply_url = str(job.get("apply_url", ""))
    if "greenhouse" in apply_url or "lever" in apply_url or "ashbyhq" in apply_url:
        score += 1

    # Penalty: generic SDE title
    if role_type == "general-sde" and "sde" not in title_lower and "software engineer" in title_lower:
        score -= 1

    return max(1, min(10, score))


def filter_and_classify(raw_json_path: str) -> dict:
    """Read raw jobs, apply all filters, return active/rejected counts and file path."""
    with open(raw_json_path) as f:
        raw_jobs: list[dict] = json.load(f)

    active: list[dict] = []
    rejected: list[dict] = []
    rejection_stats: dict[str, int] = {}

    # Title patterns that indicate wrong role type (skip)
    WRONG_ROLE_TITLE_PATTERNS = [
        r"\bfreelance\b", r"\bpart-?time\b", r"\bgig\b", r"\bcontract(?:or)?\b(?!\s*to\s*hire)",
        r"\b(?:data\s+)?analyst\s+(?:ii|iii|iv|lead|manager|director)\b",
        r"\banalytics\s+(?:lead|manager|director|engineer)\b",
        r"\b(?:engineering|product|program|project)\s+manager\b",
        r"\bvp\s+of\s+engineering\b",
        r"\bdirector\s+of\s+engineering\b",
        r"\bhead\s+of\s+engineering\b",
        r"\bdevops\s+engineer\b",
        r"\bsre\b|\bsite\s+reliability\b",
        r"\bdata\s+(?:scientist|engineer|analyst)\b",
        r"\bmachine\s+learning\s+engineer\b",
        r"\bml\s+engineer\b",
        r"\bios\s+developer|android\s+developer\b",
        r"\bqa\s+engineer|\bsdet\b|quality\s+assurance\b",
        r"\bautomation\s+engineer\b",
        r"\bproduct\s+manager\b",
        r"\bux\s+(?:designer|researcher)\b",
        r"\btechnical\s+writer\b",
        r"\bsales\s+engineer\b",
        r"\bsolutions\s+engineer\b",
        r"\bcustomer\s+success\b",
        r"\bsupport\s+engineer\b",
        r"\bsecurity\s+engineer\b",
        r"\bnetwork\s+engineer\b",
        r"\binfrastructure\s+engineer\b",
        r"\bplatform\s+engineer\b",
        r"\bhardware\s+engineer\b",
        r"\belectrical\s+engineer\b",
        r"\bmechanical\s+engineer\b",
        r"\bforward.?deployed\s+engineer\b",   # Palantir-style deployment role
        r"\bdirector\s+of\s+(?:software|product|engineering|technology|tech)\b",
        r"\bvp\s+of\s+(?:product|technology|software)\b",
        r"\bhead\s+of\s+(?:product|technology|software)\b",
        r"\brecruiter\b",          # Technical Recruiter, Talent Recruiter, etc.
        r"\btalent\s+acquisition\b",
        r"\bstaffing\s+(?:manager|coordinator)\b",
        # Management and non-dev titles
        r"^manager[,\s]",                              # "Manager, Software Engineering..."
        r"\baccount\s+(?:executive|manager)\b",        # Account Executive, Territory Account Exec
        r"\bterritory\s+account\b",
        r"\bcustomer\s+(?:engineer|success|support)\b",
        r"\bsales\s+(?:development|representative|rep)\b",
        r"\boperations\s+engineer\b",                  # Operations Engineer (DevOps/SRE variant)
        r"\bhpc\s+(?:networking|engineer)\b",          # HPC Networking — not a dev role
        r"\bsolutions\s+architect\b",
        r"\btechnical\s+account\b",
        r"\bapplication(?:s)?\s+engineer\b",           # Application Engineer — usually sales/support-adjacent
        r"\bmanager\b",                                # any remaining "X Manager" title (Engineering/Release/etc.)
        r"\bintern(?:ship)?\b",                        # internships — mismatch for an experienced-hire profile
        r"\bdirector\b",
        r"\bvp\b",
        r"\bhead\s+of\b",
        r"\bprincipal\s+engineer\b",
        r"\bpre.?sales\b",
        # Garbled HN extraction artifacts (title is raw comment text, not a real title)
        r"^(?:for|with|who|the|we|our|very|highly|looking)\b",  # starts with common words
        r"\bpeople\s+(?:with|who|that)\b",             # "people with X years", "people who can"
        r"\bvery\s+experienced\b",
        r"\bmotivated\s+people\b",
        # Language-specific roles that are NOT our stack
        r"\b(?:software|backend|senior|junior|staff)\s+engineer\s*\(\s*(?:go|golang|rust|java|python|ruby|php|c\+\+|swift|kotlin)\s*\)",
        r"\bgo\s+(?:developer|engineer)\b",
        r"\bgolang\s+(?:developer|engineer)\b",
        r"\brust\s+(?:developer|engineer)\b",
        r"\bjava\s+(?:developer|engineer|backend)\b",
        r"\bpython\s+(?:developer|engineer|backend)\b",
        r"\bruby\s+(?:developer|engineer|on\s+rails)\b",
        r"\bphp\s+(?:developer|engineer)\b",
        r"\bios\s+engineer\b",
        r"\bandroid\s+engineer\b",
        r"\b(?:ios|android)\s+developer\b",
        r"\bmobile\s+(?:developer|engineer)\b",
        r"\bembedded\s+(?:developer|engineer)\b",
        r"\bfirmware\s+engineer\b",
    ]

    for job in raw_jobs:
        title = job.get("title") or ""
        company = job.get("company") or ""
        jd_text = _clean_jd(job.get("jd_text") or "")  # strip HTML so keywords are visible
        location = job.get("location") or ""
        salary_range = job.get("salary_range")
        apply_url = str(job.get("apply_url") or "")

        def reject(reason: str):
            job_copy = dict(job)
            job_copy["rejection_reason"] = reason
            rejected.append(job_copy)
            rejection_stats[reason.split(":")[0].strip()] = rejection_stats.get(reason.split(":")[0].strip(), 0) + 1

        # CHECK 0: Wrong role type from title
        title_lower_check = title.lower()
        wrong_role = any(re.search(pat, title_lower_check, re.IGNORECASE) for pat in WRONG_ROLE_TITLE_PATTERNS)
        if wrong_role:
            reject("wrong role type — not a dev/engineering role")
            continue

        # CHECK 0.5: Seniority mismatch — driven by config/candidate_profile.yaml's max_exp_years.
        # "Senior", "Lead", "Staff", "Principal", and SDE-2/SDE-3+ titles are too senior
        # even when the JD body doesn't state an explicit year number.
        seniority_hit = any(re.search(pat, title_lower_check, re.IGNORECASE) for pat in SENIORITY_MISMATCH_PATTERNS)
        if seniority_hit:
            reject("too senior for profile (Senior/Lead/Staff/SDE-2+)")
            continue

        # CHECK 1: Apply URL
        url_issue = _check_apply_url(apply_url)
        if url_issue:
            reject(url_issue)
            continue

        # CHECK 2: IT Services block
        it_issue = _is_it_services(company, jd_text)
        if it_issue:
            reject(it_issue)
            continue

        # CHECK 3: Location / India access
        loc_issue = _check_location(location, jd_text, title)
        if loc_issue:
            reject(loc_issue)
            continue

        # CHECK 4: Role classification & stack
        role_type = _classify_role(title, jd_text)
        if role_type == "wrong_stack":
            reject(f"wrong stack — not JS/React/Node")
            continue

        # CHECK 5: Experience requirement
        exp_issue = _check_experience(jd_text, title)
        if exp_issue:
            reject(exp_issue)
            continue

        # CHECK 6: Salary
        sal_issue = _check_salary(salary_range, location)
        if sal_issue:
            reject(sal_issue)
            continue

        # ACCEPT — score and add to active
        job_copy = dict(job)
        job_copy["role_type"] = role_type
        job_copy["rejection_reason"] = None
        job_copy["relevance_score"] = _score_job(job, role_type)
        job_copy["jd_summary"] = (jd_text[:300] + "...") if len(jd_text) > 300 else jd_text
        active.append(job_copy)

    # Sort active by relevance_score
    active.sort(key=lambda j: j.get("relevance_score", 0), reverse=True)

    return {
        "active": active,
        "rejected": rejected,
        "active_count": len(active),
        "rejected_count": len(rejected),
        "rejection_stats": rejection_stats,
    }


if __name__ == "__main__":
    import argparse, sys
    sys.path.insert(0, str(Path(__file__).parent.parent))

    parser = argparse.ArgumentParser(description="Python-based job filter and classifier")
    parser.add_argument("--input", required=True, help="Raw jobs JSON path")
    parser.add_argument("--output", default="/tmp/processed_jobs.json", help="Output path for processed jobs")
    args = parser.parse_args()

    print(f"Processing {args.input}...")
    result = filter_and_classify(args.input)
    print(f"Active: {result['active_count']}")
    print(f"Rejected: {result['rejected_count']}")
    print("Rejection reasons:")
    for reason, count in sorted(result["rejection_stats"].items(), key=lambda x: -x[1]):
        print(f"  {reason}: {count}")

    all_jobs = result["active"] + result["rejected"]
    with open(args.output, "w") as f:
        json.dump(all_jobs, f, indent=2, default=str)
    print(f"Written to {args.output}")
