"""Realistic resumes and job descriptions for ATS scenario tests (AI/ML, backend, data, frontend, unrelated).

Each resume is plain text plus the structured extraction the Phase 3 pipeline would store for it.
Every extracted value appears in the text, as the grounding step requires.
"""

from typing import Any

from app.ats.jd_analysis import analyze_job_description
from app.ats.resume_facts import ResumeFacts
from app.ats.schemas import JDRequirements
from app.ats.scoring import AtsConfig, AtsResult, score_resume
from app.ats.structure import run_structure_checks
from app.tests.ats_factories import TODAY, facts, profile_data


def _skills(**groups: list[str]) -> dict[str, list[str]]:
    base: dict[str, list[str]] = {key: [] for key in (
        "programming_languages", "frameworks", "ai_ml", "databases", "cloud_devops", "tools_platforms", "other")}
    return base | groups


def _role(company: str, title: str, start: str, end: str, bullets: list[str], tech: list[str]) -> dict[str, Any]:
    return {"company": company, "job_title": title, "employment_type": "Full-time", "start_date": start,
            "end_date": end, "responsibilities": bullets, "achievements": [], "technologies": tech}


def _degree(institution: str, degree: str, field: str, graduated: str) -> dict[str, Any]:
    return {"institution": institution, "degree": degree, "specialization": field, "start_year": None,
            "graduation_year": graduated, "grade": None}


def _project(name: str, description: str, tech: list[str]) -> dict[str, Any]:
    return {"name": name, "description": description, "technologies": tech, "contributions": [], "results": []}


# --------------------------------------------------------------------------- resumes
ML_TEXT = """Priya Raman
priya.raman@example.com | +44 7700 900123 | London, UK
SUMMARY
Machine learning engineer with 5 years of experience training and deploying deep learning models.
SKILLS
Python, PyTorch, TensorFlow, scikit-learn, Pandas, NumPy, Docker, Kubernetes, AWS, MLflow, SQL
EXPERIENCE
Machine Learning Engineer, Visionary AI Ltd, Mar 2022 - Present
- Trained and deployed PyTorch computer vision models serving 3 million predictions per day.
- Built MLflow experiment tracking and model registry for 12 data scientists.
- Deployed models on Kubernetes with Docker on AWS, reducing inference cost by 35%.
Data Scientist, Insight Analytics, Jan 2020 - Feb 2022
- Built scikit-learn churn models in Python with Pandas, improving retention by 8%.
- Ran A/B tests and presented results to product teams.
EDUCATION
MSc Machine Learning, University College London, 2019
PROJECTS
Fine-tuned LLM assistant: fine-tuned a transformer model with PyTorch and Hugging Face for support tickets.
"""
ML_ANSWER: dict[str, Any] = {
    "full_name": "Priya Raman", "location": "London, UK", "headline": "Machine Learning Engineer",
    "summary": "Machine learning engineer with 5 years of experience training and deploying deep learning models.",
    "skills": _skills(programming_languages=["Python", "SQL"], ai_ml=["PyTorch", "TensorFlow", "scikit-learn", "MLflow"],
                      tools_platforms=["Pandas", "NumPy"], cloud_devops=["Docker", "Kubernetes", "AWS"]),
    "work_experience": [
        _role("Visionary AI Ltd", "Machine Learning Engineer", "Mar 2022", "Present", [
            "Trained and deployed PyTorch computer vision models serving 3 million predictions per day.",
            "Built MLflow experiment tracking and model registry for 12 data scientists.",
            "Deployed models on Kubernetes with Docker on AWS, reducing inference cost by 35%."],
            ["PyTorch", "MLflow", "Kubernetes", "Docker", "AWS"]),
        _role("Insight Analytics", "Data Scientist", "Jan 2020", "Feb 2022", [
            "Built scikit-learn churn models in Python with Pandas, improving retention by 8%.",
            "Ran A/B tests and presented results to product teams."], ["scikit-learn", "Python", "Pandas"]),
    ],
    "education": [_degree("University College London", "MSc Machine Learning", "Machine Learning", "2019")],
    "projects": [_project("Fine-tuned LLM assistant",
                          "fine-tuned a transformer model with PyTorch and Hugging Face for support tickets.",
                          ["PyTorch", "Hugging Face"])],
    "certifications": [], "achievements": [],
}

BACKEND_TEXT = """Daniel Okafor
daniel.okafor@example.com | +1 415 555 0142 | San Francisco, CA
SUMMARY
Backend developer with 7 years of experience building APIs in Java and Go.
SKILLS
Java, Spring Boot, Golang, PostgreSQL, Redis, Kafka, Docker, Kubernetes, GCP, gRPC, REST APIs
EXPERIENCE
Senior Backend Engineer, Paystream Inc, Jun 2021 - Present
- Designed REST APIs and gRPC services in Java and Spring Boot handling 20,000 requests per second.
- Built event-driven payment pipelines on Kafka and PostgreSQL.
- Led on-call rotation and mentored 3 engineers.
Backend Developer, ShopGrid, Aug 2018 - May 2021
- Built Golang microservices with Redis caching, cutting p99 latency by 45%.
- Containerised services with Docker and deployed them to Kubernetes on GCP.
EDUCATION
BSc Computer Science, University of Lagos, 2017
"""
BACKEND_ANSWER: dict[str, Any] = {
    "full_name": "Daniel Okafor", "location": "San Francisco, CA", "headline": "Senior Backend Engineer",
    "summary": "Backend developer with 7 years of experience building APIs in Java and Go.",
    "skills": _skills(programming_languages=["Java", "Golang"], frameworks=["Spring Boot", "gRPC"],
                      databases=["PostgreSQL", "Redis"], cloud_devops=["Docker", "Kubernetes", "GCP"],
                      tools_platforms=["Kafka"], other=["REST APIs"]),
    "work_experience": [
        _role("Paystream Inc", "Senior Backend Engineer", "Jun 2021", "Present", [
            "Designed REST APIs and gRPC services in Java and Spring Boot handling 20,000 requests per second.",
            "Built event-driven payment pipelines on Kafka and PostgreSQL.",
            "Led on-call rotation and mentored 3 engineers."], ["Java", "Spring Boot", "Kafka", "PostgreSQL"]),
        _role("ShopGrid", "Backend Developer", "Aug 2018", "May 2021", [
            "Built Golang microservices with Redis caching, cutting p99 latency by 45%.",
            "Containerised services with Docker and deployed them to Kubernetes on GCP."],
            ["Golang", "Redis", "Docker", "Kubernetes", "GCP"]),
    ],
    "education": [_degree("University of Lagos", "BSc Computer Science", "Computer Science", "2017")],
    "projects": [], "certifications": [], "achievements": [],
}

DATA_TEXT = """Sofia Lindqvist
sofia.lindqvist@example.com | +46 70 123 45 67 | Stockholm, Sweden
SUMMARY
Data engineer with 4 years of experience building batch and streaming pipelines.
SKILLS
Python, SQL, Apache Spark, Apache Airflow, dbt, Snowflake, Kafka, AWS, Terraform
EXPERIENCE
Data Engineer, Nordic Retail Group, Apr 2021 - Present
- Built Apache Spark and Airflow pipelines loading 500 GB per day into Snowflake.
- Modelled sales data with dbt, reducing report build time from 6 hours to 40 minutes.
- Streamed clickstream events from Kafka into the data lake on AWS.
Junior Data Engineer, Fintrack AB, Sep 2019 - Mar 2021
- Wrote SQL and Python ETL jobs and provisioned AWS infrastructure with Terraform.
EDUCATION
BSc Statistics, Uppsala University, 2019
"""
DATA_ANSWER: dict[str, Any] = {
    "full_name": "Sofia Lindqvist", "location": "Stockholm, Sweden", "headline": "Data Engineer",
    "summary": "Data engineer with 4 years of experience building batch and streaming pipelines.",
    "skills": _skills(programming_languages=["Python", "SQL"], tools_platforms=["Apache Spark", "Apache Airflow", "dbt"],
                      databases=["Snowflake"], cloud_devops=["AWS", "Terraform"], other=["Kafka"]),
    "work_experience": [
        _role("Nordic Retail Group", "Data Engineer", "Apr 2021", "Present", [
            "Built Apache Spark and Airflow pipelines loading 500 GB per day into Snowflake.",
            "Modelled sales data with dbt, reducing report build time from 6 hours to 40 minutes.",
            "Streamed clickstream events from Kafka into the data lake on AWS."],
            ["Apache Spark", "Apache Airflow", "Snowflake", "dbt", "Kafka", "AWS"]),
        _role("Fintrack AB", "Junior Data Engineer", "Sep 2019", "Mar 2021", [
            "Wrote SQL and Python ETL jobs and provisioned AWS infrastructure with Terraform."],
            ["SQL", "Python", "Terraform", "AWS"]),
    ],
    "education": [_degree("Uppsala University", "BSc Statistics", "Statistics", "2019")],
    "projects": [], "certifications": [], "achievements": [],
}

FRONTEND_TEXT = """Lucas Moreau
lucas.moreau@example.com | +33 6 12 34 56 78 | Lyon, France
SUMMARY
Frontend developer with 3 years of experience building accessible web applications.
SKILLS
JavaScript, TypeScript, React, Next.js, HTML, CSS, Tailwind CSS, Jest, Figma
EXPERIENCE
Frontend Developer, Atelier Digital, Feb 2022 - Present
- Built a React and TypeScript design system used by 6 product teams.
- Migrated the marketing site to Next.js, improving Lighthouse performance from 62 to 95.
- Wrote Jest and Testing Library tests, raising coverage to 85%.
Junior Web Developer, Studio Pixel, Jan 2021 - Jan 2022
- Built responsive pages in HTML, CSS and JavaScript from Figma designs.
EDUCATION
Diploma in Web Development, OpenClassrooms, 2020
PROJECTS
Recipe finder: a Next.js and Tailwind CSS app with offline support.
"""
FRONTEND_ANSWER: dict[str, Any] = {
    "full_name": "Lucas Moreau", "location": "Lyon, France", "headline": "Frontend Developer",
    "summary": "Frontend developer with 3 years of experience building accessible web applications.",
    "skills": _skills(programming_languages=["JavaScript", "TypeScript", "HTML", "CSS"],
                      frameworks=["React", "Next.js", "Tailwind CSS"], tools_platforms=["Jest", "Figma"]),
    "work_experience": [
        _role("Atelier Digital", "Frontend Developer", "Feb 2022", "Present", [
            "Built a React and TypeScript design system used by 6 product teams.",
            "Migrated the marketing site to Next.js, improving Lighthouse performance from 62 to 95.",
            "Wrote Jest and Testing Library tests, raising coverage to 85%."], ["React", "TypeScript", "Next.js", "Jest"]),
        _role("Studio Pixel", "Junior Web Developer", "Jan 2021", "Jan 2022", [
            "Built responsive pages in HTML, CSS and JavaScript from Figma designs."],
            ["HTML", "CSS", "JavaScript", "Figma"]),
    ],
    "education": [_degree("OpenClassrooms", "Diploma in Web Development", "Web Development", "2020")],
    "projects": [_project("Recipe finder", "a Next.js and Tailwind CSS app with offline support.",
                          ["Next.js", "Tailwind CSS"])],
    "certifications": [], "achievements": [],
}

# --------------------------------------------------------------------------- job descriptions
ML_JD = """Machine Learning Engineer
We are looking for an ML engineer to take models from research to production.
Responsibilities:
- Train and deploy deep learning models for computer vision
- Build MLOps tooling for experiment tracking and model monitoring
- Collaborate with data scientists to productionise models
Requirements:
- 3+ years of experience in machine learning engineering
- Strong Python and PyTorch skills
- Experience with Docker, Kubernetes and MLflow
- Master's degree in Computer Science, Machine Learning or a related field
Nice to have:
- Experience with TensorFlow or JAX
- Familiarity with AWS SageMaker
"""

BACKEND_JD = """Backend Developer (Java)
Join our payments team building high-throughput services.
Responsibilities:
- Design and build REST APIs and event-driven services for payments
- Own service reliability, monitoring and on-call
- Mentor engineers and review code
Requirements:
- 5+ years of experience in backend development
- Strong Java and Spring Boot skills
- Experience with PostgreSQL and Kafka
- Experience with Docker and Kubernetes
- Bachelor's degree in Computer Science or equivalent experience
Nice to have:
- Golang
- Experience with AWS or GCP
"""

DATA_JD = """Data Engineer
Help us build a modern data platform.
Responsibilities:
- Build and maintain batch and streaming data pipelines
- Model data in the warehouse for analytics teams
- Manage cloud infrastructure as code
Requirements:
- 3+ years of experience as a data engineer
- Strong SQL and Python
- Experience with Apache Spark and Apache Airflow
- Experience with Snowflake or BigQuery
Nice to have:
- dbt
- Terraform
- Kafka
"""

FRONTEND_JD = """Frontend Developer
We build accessible web products for the public sector.
Responsibilities:
- Build accessible, responsive user interfaces
- Develop and maintain our design system components
- Write automated tests for frontend code
Requirements:
- 2+ years of experience in frontend development
- Strong JavaScript, TypeScript and React skills
- Solid HTML and CSS
- Experience with Jest or Cypress
Nice to have:
- Next.js
- Experience with GraphQL
"""

UNRELATED_JD = """Registered Nurse - Intensive Care Unit
Our hospital is hiring registered nurses for the adult ICU.
Responsibilities:
- Provide direct patient care to critically ill adults
- Administer medications and monitor patient vital signs
- Work with physicians and families on care plans
Requirements:
- Active RN license
- BLS and ACLS certification
- 2+ years of ICU nursing experience
- Bachelor of Science in Nursing (BSN)
"""

RESUMES = {"ml": (ML_TEXT, ML_ANSWER), "backend": (BACKEND_TEXT, BACKEND_ANSWER), "data": (DATA_TEXT, DATA_ANSWER),
           "frontend": (FRONTEND_TEXT, FRONTEND_ANSWER)}
JDS = {"ml": ML_JD, "backend": BACKEND_JD, "data": DATA_JD, "frontend": FRONTEND_JD, "unrelated": UNRELATED_JD}


def resume_facts(name: str, *, extraction: bool = True) -> ResumeFacts:
    text, answer = RESUMES[name]
    return facts(text, data=profile_data(answer, full_name=answer["full_name"]), extraction=extraction)


def analyse(resume: str | ResumeFacts, jd: str | JDRequirements, *, jd_text: str | None = None,
            config: AtsConfig | None = None) -> AtsResult:
    resume_obj = resume_facts(resume) if isinstance(resume, str) else resume
    if isinstance(jd, str):
        jd_text = JDS[jd] if jd in JDS else jd
        requirements = analyze_job_description(jd_text)
    else:
        requirements = jd
    checks = run_structure_checks(resume_obj, TODAY)
    return score_resume(jd=requirements, jd_text=jd_text or "", facts=resume_obj, checks=checks, today=TODAY,
                        config=config or AtsConfig())
