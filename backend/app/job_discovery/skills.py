"""Deterministic skill recognition for job descriptions.

Only skills that are literally named in the text are reported, using a curated
vocabulary with aliases. Nothing is inferred from a job title or seniority.
Ambiguous short names (Go, R, C, React, Spark ...) are matched case-sensitively,
and Go / R / C only when another programming language is named on the same line.
"""

import re
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class SkillTerm:
    name: str
    aliases: tuple[str, ...] = ()
    case_sensitive: bool = False
    # Only counted when another programming language appears on the same line.
    needs_language_context: bool = False
    is_language: bool = False
    # False when the canonical name itself is too ambiguous to search for.
    include_name: bool = True


def _lang(
    name: str, *aliases: str, case_sensitive: bool = False, context: bool = False, include_name: bool = True
) -> SkillTerm:
    return SkillTerm(name, aliases, case_sensitive, context, True, include_name)


def _skill(name: str, *aliases: str, case_sensitive: bool = False, include_name: bool = True) -> SkillTerm:
    return SkillTerm(name, aliases, case_sensitive, include_name=include_name)


VOCABULARY: tuple[SkillTerm, ...] = (
    # Programming languages
    _lang("Python"),
    _lang("Java"),
    _lang("JavaScript", "Javascript", "ECMAScript"),
    _lang("TypeScript"),
    _lang("Go", "Golang", include_name=False),
    _lang("Go", case_sensitive=True, context=True),
    _lang("Rust", case_sensitive=True),
    _lang("C++", "cpp"),
    _lang("C#", "C Sharp"),
    _lang("C", case_sensitive=True, context=True),
    _lang("Ruby"),
    _lang("PHP"),
    _lang("Kotlin"),
    _lang("Swift", case_sensitive=True),
    _lang("Scala", case_sensitive=True),
    _lang("R", case_sensitive=True, context=True),
    _lang("Objective-C", "ObjC"),
    _lang("Dart", case_sensitive=True),
    _lang("Elixir"),
    _lang("Erlang"),
    _lang("Haskell"),
    _lang("Clojure"),
    _lang("Perl", case_sensitive=True),
    _lang("Lua", case_sensitive=True),
    _lang("MATLAB", "Matlab"),
    _lang("Julia", case_sensitive=True),
    _lang("Bash", "Shell scripting"),
    _lang("PowerShell"),
    _lang("SQL", case_sensitive=True),
    _lang("Solidity"),
    _lang("COBOL"),
    _lang("Fortran"),
    _lang("Groovy", case_sensitive=True),
    _lang("Visual Basic", "VB.NET"),
    # Web and mobile frameworks
    _skill("React", "React.js", "ReactJS", case_sensitive=True),
    _skill("React Native"),
    _skill("Next.js", "NextJS"),
    _skill("Vue.js", "Vue", "VueJS", case_sensitive=True),
    _skill("Nuxt", case_sensitive=True),
    _skill("Angular", case_sensitive=True),
    _skill("AngularJS"),
    _skill("Svelte"),
    _skill("Node.js", "NodeJS"),
    _skill("Node.js", "Node", case_sensitive=True, include_name=False),
    _skill("Express.js", "ExpressJS"),
    _skill("NestJS"),
    _skill("Django"),
    _skill("Flask", case_sensitive=True),
    _skill("FastAPI"),
    _skill("Spring Boot", "Spring Framework", "Spring MVC"),
    _skill("Ruby on Rails", "Rails", case_sensitive=True),
    _skill("Laravel"),
    _skill("Symfony"),
    _skill(".NET", "dotnet", "ASP.NET", ".NET Core"),
    _skill("Flutter"),
    _skill("SwiftUI"),
    _skill("Jetpack Compose"),
    _skill("jQuery"),
    _skill("Redux"),
    _skill("GraphQL"),
    _skill("REST APIs", "REST", "RESTful", case_sensitive=True),
    _skill("gRPC"),
    _skill("HTML", "HTML5", case_sensitive=True),
    _skill("CSS", "CSS3", case_sensitive=True),
    _skill("Tailwind CSS", "Tailwind"),
    _skill("Sass", "SCSS", case_sensitive=True),
    _skill("Webpack"),
    _skill("Vite", case_sensitive=True),
    # Data, AI and ML
    _skill("Machine Learning"),
    _skill("Machine Learning", "ML", case_sensitive=True, include_name=False),
    _skill("Deep Learning"),
    _skill("Natural Language Processing"),
    _skill("Natural Language Processing", "NLP", case_sensitive=True, include_name=False),
    _skill("Computer Vision"),
    _skill("Large Language Models"),
    _skill("Large Language Models", "LLM", "LLMs", case_sensitive=True, include_name=False),
    _skill("Generative AI", "GenAI"),
    _skill("Retrieval-Augmented Generation", "RAG", case_sensitive=True),
    _skill("PyTorch"),
    _skill("TensorFlow"),
    _skill("Keras"),
    _skill("scikit-learn", "sklearn", "scikit learn"),
    _skill("Hugging Face", "HuggingFace"),
    _skill("LangChain"),
    _skill("LangGraph"),
    _skill("OpenAI API"),
    _skill("XGBoost"),
    _skill("LightGBM"),
    _skill("pandas", "Pandas"),
    _skill("NumPy"),
    _skill("SciPy"),
    _skill("Jupyter"),
    _skill("MLflow"),
    _skill("Kubeflow"),
    _skill("Apache Spark", "Spark", "PySpark", case_sensitive=True),
    _skill("Hadoop"),
    _skill("Apache Kafka", "Kafka"),
    _skill("Apache Airflow", "Airflow"),
    _skill("dbt", case_sensitive=True),
    _skill("Databricks"),
    _skill("Snowflake", case_sensitive=True),
    _skill("BigQuery"),
    _skill("Redshift"),
    _skill("Apache Flink", "Flink"),
    _skill("ETL", case_sensitive=True),
    _skill("Data Warehousing", "Data Warehouse"),
    _skill("Tableau"),
    _skill("Power BI", "PowerBI"),
    _skill("Looker", case_sensitive=True),
    _skill("Excel", case_sensitive=True),
    _skill("Statistics", "Statistical analysis", case_sensitive=False),
    _skill("A/B Testing", "AB testing", "A/B tests"),
    # Databases
    _skill("PostgreSQL", "Postgres"),
    _skill("MySQL"),
    _skill("MariaDB"),
    _skill("SQLite"),
    _skill("Microsoft SQL Server", "SQL Server", "MSSQL", "T-SQL"),
    _skill("Oracle Database", "Oracle DB", "PL/SQL"),
    _skill("MongoDB", "Mongo"),
    _skill("Redis", case_sensitive=True),
    _skill("Elasticsearch", "ElasticSearch", "OpenSearch"),
    _skill("Cassandra", case_sensitive=True),
    _skill("DynamoDB"),
    _skill("Neo4j"),
    _skill("ClickHouse"),
    _skill("pgvector"),
    _skill("Pinecone", case_sensitive=True),
    _skill("NoSQL"),
    # Cloud and DevOps
    _skill("AWS", "Amazon Web Services", case_sensitive=True),
    _skill("Microsoft Azure", "Azure", case_sensitive=True),
    _skill("Google Cloud", "GCP", "Google Cloud Platform"),
    _skill("Docker"),
    _skill("Kubernetes", "K8s"),
    _skill("Helm", case_sensitive=True),
    _skill("Terraform"),
    _skill("Ansible"),
    _skill("Pulumi"),
    _skill("CloudFormation"),
    _skill("CI/CD", "CI / CD", "continuous integration"),
    _skill("Jenkins"),
    _skill("GitHub Actions"),
    _skill("GitLab CI", "GitLab CI/CD"),
    _skill("CircleCI"),
    _skill("ArgoCD", "Argo CD"),
    _skill("Linux", case_sensitive=False),
    _skill("Nginx"),
    _skill("Prometheus"),
    _skill("Grafana"),
    _skill("Datadog"),
    _skill("Serverless"),
    _skill("AWS Lambda", "Lambda", case_sensitive=True),
    _skill("Microservices", "microservice architecture"),
    _skill("RabbitMQ"),
    # Tools and practices
    _skill("Git", case_sensitive=True),
    _skill("GitHub", case_sensitive=True),
    _skill("GitLab"),
    _skill("Jira", case_sensitive=True),
    _skill("Confluence", case_sensitive=True),
    _skill("Figma"),
    _skill("Agile", case_sensitive=True),
    _skill("Scrum", case_sensitive=True),
    _skill("Test-Driven Development", "TDD"),
    _skill("Unit Testing", "unit tests"),
    _skill("Jest", case_sensitive=True),
    _skill("Cypress", case_sensitive=True),
    _skill("Playwright"),
    _skill("Selenium"),
    _skill("pytest"),
    _skill("Salesforce"),
    _skill("SAP", case_sensitive=True),
    _skill("Unity", case_sensitive=True),
    _skill("Unreal Engine"),
    _skill("OAuth", "OAuth2", "OAuth 2.0"),
    _skill("Cybersecurity", "Information Security", "InfoSec"),
    _skill("Penetration Testing", "pentesting"),
)


@dataclass(frozen=True)
class _Compiled:
    term: SkillTerm
    pattern: re.Pattern[str]


def _alias_regex(alias: str) -> str:
    escaped = re.escape(alias).replace(r"\ ", r"[\s-]+")
    # Word boundaries that also work for names ending in symbols (C++, C#, .NET).
    return rf"(?<![\w.+#&/-]){escaped}(?![\w+#&]|\.\w|-\w)"


@lru_cache(maxsize=1)
def _compiled() -> tuple[_Compiled, ...]:
    compiled: list[_Compiled] = []
    for term in VOCABULARY:
        aliases = (term.name, *term.aliases) if term.include_name else term.aliases
        alternatives = "|".join(_alias_regex(alias) for alias in sorted(set(aliases), key=len, reverse=True))
        flags = 0 if term.case_sensitive else re.IGNORECASE
        compiled.append(_Compiled(term, re.compile(alternatives, flags)))
    return tuple(compiled)


def skill_mentions(line: str) -> list[tuple[int, int, str]]:
    """``(start, end, canonical name)`` of each skill mentioned in one line, in order of position."""
    hits: list[tuple[int, int, SkillTerm]] = []
    for item in _compiled():
        match = item.pattern.search(line)
        if match:
            hits.append((match.start(), match.end(), item.term))
    # "GitHub Actions" also contains "GitHub": keep only the longest overlapping name.
    hits = [
        hit for hit in hits
        if not any(
            other[0] <= hit[0] and hit[1] <= other[1] and (other[1] - other[0]) > (hit[1] - hit[0])
            and other[2].name != hit[2].name
            for other in hits
        )
    ]
    has_other_language = any(term.is_language and not term.needs_language_context for _, _, term in hits)
    return [
        (start, end, term.name)
        for start, end, term in sorted(hits, key=lambda hit: hit[0])
        if not (term.needs_language_context and not has_other_language)
    ]


def find_skills(text: str) -> list[str]:
    """Canonical skill names found in ``text``, in order of first appearance, without duplicates."""
    found: dict[str, int] = {}
    for line in text.splitlines() or [text]:
        for _start, _end, name in skill_mentions(line):
            found.setdefault(name, len(found))
    # "Go" can come from two vocabulary entries; dict keys already deduplicate.
    return [name for name, _ in sorted(found.items(), key=lambda item: item[1])]


def surface_forms(text: str, skill: str) -> set[str]:
    """How ``text`` writes ``skill``: the matched spellings, case-folded ({"k8s"}, {"kubernetes"}).

    Two texts that share a surface form name the skill identically (an exact keyword
    match); two texts that only share the canonical skill use different aliases
    (a recognised synonym, e.g. "Postgres" and "PostgreSQL").
    """
    forms: set[str] = set()
    for item in _compiled():
        if item.term.name != skill:
            continue
        for match in item.pattern.finditer(text):
            forms.add(" ".join(match.group(0).casefold().replace("-", " ").split()))
    return forms


def is_programming_language(skill: str) -> bool:
    return any(term.is_language for term in VOCABULARY if term.name == skill)
