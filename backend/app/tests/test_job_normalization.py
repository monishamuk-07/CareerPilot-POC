"""HTML cleanup, URL safety, and deterministic attribute extraction."""

import pytest

from app.job_discovery.attributes import (
    country_from_location,
    employment_from_source,
    employment_from_title,
    extract_experience,
    extract_salary_from_lines,
    normalize_interval,
    parse_salary_text,
    workplace_from_description,
    workplace_from_label,
    workplace_from_source,
)
from app.job_discovery.html_text import html_to_blocks, render_blocks, strip_tags, text_to_blocks
from app.job_discovery.normalization import (
    normalize_company_key,
    normalize_location_key,
    normalize_source_job,
    normalize_title_key,
)
from app.job_discovery.skills import find_skills
from app.job_discovery.urls import UnsafeUrlError, canonical_url, validate_public_url
from app.models.job import EmploymentType, SalaryInterval, WorkplaceType
from app.tests.job_factories import aggregator_job, source_job


# ---------------------------------------------------------------------- HTML cleanup
def test_html_is_converted_to_structured_plain_text() -> None:
    blocks = html_to_blocks(
        "<h2>About</h2><p>We build&nbsp;tools.</p><ul><li>First</li><li>Second<br>line</li></ul>"
        "<p><strong>Requirements</strong></p><p>Python &amp; SQL</p>"
    )
    assert [(block.kind, block.text) for block in blocks] == [
        ("heading", "About"),
        ("paragraph", "We build tools."),
        ("bullet", "First"),
        ("bullet", "Second line"),
        ("heading", "Requirements"),
        ("paragraph", "Python & SQL"),
    ]
    assert render_blocks(blocks) == (
        "About\nWe build tools.\n\n- First\n- Second line\n\nRequirements\nPython & SQL"
    )


def test_scripts_styles_and_event_handlers_never_survive() -> None:
    text = render_blocks(
        html_to_blocks(
            '<p onclick="steal()">Hello</p><script>alert("x")</script><style>p{}</style>'
            '<iframe src="https://evil.example"></iframe><img src=x onerror=alert(1)><p>World</p>'
        )
    )
    assert text == "Hello\n\nWorld"
    assert "alert" not in text and "<" not in text


def test_entity_escaped_html_is_unescaped_before_parsing() -> None:
    text = render_blocks(html_to_blocks("&lt;p&gt;Hi &amp;amp; welcome&lt;/p&gt;&lt;script&gt;x()&lt;/script&gt;"))
    assert text == "Hi & welcome"


def test_malformed_html_does_not_raise() -> None:
    assert render_blocks(html_to_blocks("<p>Unclosed <b>bold <li>item</div></ul>")) != ""
    assert html_to_blocks(None) == [] and html_to_blocks("") == []


def test_plain_text_bullets_and_headings_are_recognised() -> None:
    blocks = text_to_blocks("Responsibilities:\n• Build APIs\n2) Review code\n\nWe are a small team.")
    assert [(block.kind, block.text) for block in blocks] == [
        ("heading", "Responsibilities"),
        ("bullet", "Build APIs"),
        ("bullet", "Review code"),
        ("paragraph", "We are a small team."),
    ]


def test_titles_lose_search_highlight_markup() -> None:
    assert strip_tags("<strong>Python</strong> Developer") == "Python Developer"


# ---------------------------------------------------------------------- URL safety
@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,hi",
        "ftp://example.com/job",
        "https://user:pass@example.com/job",
        "http://localhost/job",
        "http://127.0.0.1/job",
        "http://10.0.0.5/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/job",
        "https://intranet/job",
        "https://jobs.corp.internal/1",
        "https://example.com:8443/job",
        "https://exa mple.com/job",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_unsafe_urls_are_rejected(url: str) -> None:
    with pytest.raises(UnsafeUrlError):
        validate_public_url(url)


def test_public_urls_are_accepted_and_normalised() -> None:
    assert validate_public_url(" HTTPS://Jobs.Example.com/apply?id=1 ") == "https://jobs.example.com/apply?id=1"
    assert validate_public_url(None) is None and validate_public_url("  ") is None


def test_canonical_urls_drop_tracking_and_need_a_specific_path() -> None:
    assert canonical_url("https://www.boards.greenhouse.io/acme/jobs/123/?gh_src=abc&utm_source=x#top") == (
        "https://boards.greenhouse.io/acme/jobs/123"
    )
    assert canonical_url("https://jobs.lever.co/acme/abc-123/apply?lever-source=LinkedIn") == (
        "https://jobs.lever.co/acme/abc-123"
    )
    assert canonical_url("https://acme.com/careers?gh_jid=42") == "https://acme.com/careers?gh_jid=42"
    assert canonical_url("https://acme.com/careers") is None  # a listing page, not one posting
    assert canonical_url("javascript:alert(1)") is None


# ---------------------------------------------------------------------- titles, companies, locations
def test_title_keys_are_comparable_without_merging_different_roles() -> None:
    assert normalize_title_key("Sr. Software Engineer (m/w/d) - Remote") == normalize_title_key(
        "Senior Software Engineer"
    )
    assert normalize_title_key("Software Engineer II") == "software engineer 2"
    assert normalize_title_key("Contract Manager") == "contract manager"  # not just "manager"
    assert normalize_title_key("Backend Engineer") != normalize_title_key("Frontend Engineer")


def test_company_keys_ignore_legal_suffixes() -> None:
    assert normalize_company_key("Example Analytics GmbH") == "example analytics"
    assert normalize_company_key("The Example Company, Inc.") == "example"
    assert normalize_company_key("Procter & Gamble Co.") == "procter and gamble"
    assert normalize_company_key(None) is None


def test_location_keys_use_the_first_place_name() -> None:
    assert normalize_location_key("Berlin, Germany") == normalize_location_key("Berlin")
    assert normalize_location_key("São Paulo - SP") == "sao paulo"


def test_country_is_only_set_when_stated() -> None:
    assert country_from_location("San Francisco, CA") == "US"
    assert country_from_location("Toronto, ON") == "CA"
    assert country_from_location("Remote - UK") == "GB"
    assert country_from_location("Bengaluru, Karnataka, India") == "IN"
    assert country_from_location("Berlin") is None  # a city alone is not enough
    assert country_from_location("New York, NY; London, UK") is None  # several countries


# ---------------------------------------------------------------------- employment and workplace
def test_employment_types_map_from_provider_wording() -> None:
    assert employment_from_source("Full-time") == EmploymentType.FULL_TIME
    assert employment_from_source("full_time") == EmploymentType.FULL_TIME
    assert employment_from_source("Part Time") == EmploymentType.PART_TIME
    assert employment_from_source("Intern") == EmploymentType.INTERNSHIP
    assert employment_from_source("Contract") == EmploymentType.CONTRACT
    assert employment_from_source("permanent") is None  # says nothing about hours
    assert employment_from_title("Data Science Intern") == EmploymentType.INTERNSHIP
    assert employment_from_title("Contract Manager") is None


def test_workplace_types_need_explicit_statements() -> None:
    assert workplace_from_source("on-site") == WorkplaceType.ONSITE
    assert workplace_from_source("unspecified") is None
    assert workplace_from_label("Remote - US") == WorkplaceType.REMOTE
    assert workplace_from_label("London (Hybrid)") == WorkplaceType.HYBRID
    assert workplace_from_label("London") is None
    assert workplace_from_description("This role is fully remote within the EU.") == WorkplaceType.REMOTE
    assert workplace_from_description("We value remote collaboration tools.") is None
    assert workplace_from_description("Fully remote. This role is hybrid.") is None  # contradictory


# ---------------------------------------------------------------------- experience
@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (["5+ years of experience with Python"], (5, None)),
        (["3-5 years of experience in backend development"], (3, 5)),
        (["At least two years of professional experience"], (2, None)),
        (["Minimum 3 years exp."], (3, None)),
        (["4 to 6 yrs experience; 7+ years experience is a plus"], (4, 6)),
        (["We were founded 10 years ago and serve 2 million users"], None),
        (["Offer valid for 2 years"], None),
        (["Experience with Kubernetes is a plus"], None),
    ],
)
def test_experience_is_read_only_from_explicit_statements(
    lines: list[str], expected: tuple[int, int | None] | None
) -> None:
    result = extract_experience(lines)
    assert (None if result is None else (result.minimum, result.maximum)) == expected


# ---------------------------------------------------------------------- salary
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$120,000 - $150,000 a year", (120000, 150000, "USD", "year")),
        ("£45k-£55k per annum", (45000, 55000, "GBP", "year")),
        ("€65,000 – €80,000", (65000, 80000, "EUR", None)),
        ("17,600 UAH", (17600, 17600, "UAH", None)),
        ("Up to $80k", (None, 80000, "USD", None)),
        ("From €50.000 per year", (50000, None, "EUR", "year")),
        ("$45.50/hr", (45.5, 45.5, "USD", "hour")),
        ("₹12,00,000 per annum", (1200000, 1200000, "INR", "year")),
    ],
)
def test_salary_text_is_parsed(text: str, expected: tuple[object, ...]) -> None:
    result = parse_salary_text(text, "US")
    assert result is not None
    interval = result.interval.value if result.interval else None
    assert (result.minimum, result.maximum, result.currency, interval) == expected


@pytest.mark.parametrize("text", ["We raised $50M in funding", "$2.5 billion valuation", "90000 - 110000", ""])
def test_unclear_salary_text_is_ignored(text: str) -> None:
    assert parse_salary_text(text, "US") is None


def test_salary_in_descriptions_needs_pay_context() -> None:
    assert extract_salary_from_lines(["Series B: raised $40,000,000 from investors"], "US") is None
    found = extract_salary_from_lines(["Compensation: $160,000 - $200,000 + equity"], "US")
    assert found is not None and (found.minimum, found.maximum) == (160000, 200000)


def test_salary_intervals_normalise_provider_wording() -> None:
    assert normalize_interval("per-year-salary") == SalaryInterval.YEAR
    assert normalize_interval("per-hour-wage") == SalaryInterval.HOUR
    assert normalize_interval("month") == SalaryInterval.MONTH
    assert normalize_interval("one-time") is None


# ---------------------------------------------------------------------- skills
def test_skills_are_matched_literally_with_ambiguity_guards() -> None:
    assert find_skills("We use Python, Go and R for analysis.") == ["Python", "Go", "R"]
    assert find_skills("Let's go to market fast. Our R&D team will react quickly.") == []
    assert find_skills("C++, C# and .NET; Node.js; React") == ["C++", "C#", ".NET", "Node.js", "React"]
    assert find_skills("Spring 2026 internship. Express interest by email.") == []
    # "GitHub Actions" is not also reported as "GitHub".
    assert find_skills("CI/CD with GitHub Actions; scikit-learn; PostgreSQL") == [
        "CI/CD", "GitHub Actions", "scikit-learn", "PostgreSQL"
    ]
    assert find_skills("Code on GitHub, deploy with GitHub Actions") == ["GitHub", "GitHub Actions"]


# ---------------------------------------------------------------------- full normalisation
def test_full_listing_is_normalised_with_provenance() -> None:
    job = normalize_source_job(source_job())

    assert job.title == "Senior Backend Engineer"
    assert job.company_normalized == "example analytics"
    assert job.country == "DE" and job.field_sources["country"]["origin"] == "extracted"
    assert job.responsibilities == [
        "Design and build REST APIs in Python and FastAPI",
        "Own PostgreSQL schemas and query performance",
        "Deploy services on AWS with Docker",
    ]
    assert job.required_skills == ["Python", "SQL"]
    assert job.preferred_skills == ["Kubernetes"]
    assert {"FastAPI", "PostgreSQL", "AWS", "Docker", "Kubernetes"} <= set(job.skills)
    assert (job.experience_min, job.experience_max) == (4, None)
    assert (job.salary_min, job.salary_max, job.salary_currency, job.salary_interval) == (
        65000, 80000, "EUR", "year"
    )
    assert job.field_sources["salary"]["origin"] == "extracted"
    assert job.application_url_kind == "employer"
    assert job.canonical_url == "https://boards.greenhouse.io/example/jobs/1001"
    assert job.dedup_key is not None and len(job.content_hash) == 64
    assert "<" not in job.description


def test_missing_information_stays_empty() -> None:
    job = normalize_source_job(
        source_job(
            title="Office Coordinator",
            location=None,
            description_html="<p>Help keep our office running smoothly.</p>",
            posted_at=None,
            source_url=None,
            application_url=None,
        )
    )
    assert job.location is None and job.country is None
    assert job.employment_type == "unknown" and job.workplace_type == "unknown"
    assert job.experience_min is None and job.experience_max is None
    assert job.salary_min is None and job.salary_max is None and job.salary_currency is None
    assert job.skills == [] and job.required_skills == [] and job.responsibilities == []
    assert job.application_url is None and job.application_url_kind == "none"
    assert job.canonical_url is None
    assert set(job.field_sources) == {"company_name", "description"}


def test_aggregator_listing_keeps_source_salary_and_snippet_flag() -> None:
    job = normalize_source_job(aggregator_job())
    assert job.description_is_snippet
    assert job.application_url_kind == "aggregator" and job.canonical_url is None
    assert (job.salary_min, job.salary_max, job.salary_currency) == (65000, 80000, "EUR")
    assert job.field_sources["salary"]["origin"] == "source"
    assert job.field_sources["country"]["origin"] == "source"


def test_unsafe_provider_urls_are_dropped() -> None:
    job = normalize_source_job(source_job(application_url="javascript:alert(1)", source_url="http://10.0.0.1/x"))
    assert job.application_url is None and job.source_url is None and job.application_url_kind == "none"
