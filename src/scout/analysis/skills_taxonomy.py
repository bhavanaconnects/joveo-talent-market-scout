"""Curated skill taxonomy: canonical name, category, aliases.

Why a curated list instead of asking an LLM to extract skills?
  * Deterministic and testable: the same posting always gives the same skills.
  * No hallucinated skills and no per-posting LLM cost, even for 500+ postings.
  * Aliases merge variants ("PowerBI" / "Power BI" -> "Power BI").
Trade-off (documented as a limitation): skills outside this list are not counted.

``not_followed_by`` lists words that signal the alias is used as an ordinary
English word, e.g. "excel in a fast-paced team" is not the Excel spreadsheet.
Single letters such as R or C are deliberately matched only through longer
aliases ("r programming") because bare "r" would match "R&D".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class Skill:
    name: str
    category: str  # "technical" | "professional"
    aliases: Tuple[str, ...]
    not_followed_by: Tuple[str, ...] = ()


def _t(name: str, *aliases: str, nfb: Tuple[str, ...] = ()) -> Skill:
    return Skill(name, "technical", tuple(aliases) or (name.lower(),), nfb)


def _p(name: str, *aliases: str) -> Skill:
    return Skill(name, "professional", tuple(aliases) or (name.lower(),))


TAXONOMY: Tuple[Skill, ...] = (
    # --- languages
    _t("Python", "python"), _t("SQL", "sql"), _t("R", "r programming", "r language", "rstudio", "r studio"),
    _t("Java", "java"), _t("JavaScript", "javascript"), _t("TypeScript", "typescript"),
    _t("C++", "c++"), _t("C#", "c#"), _t(".NET", ".net", "dotnet", "asp.net"), _t("Go", "golang"),
    _t("Ruby", "ruby"), _t("PHP", "php"), _t("Scala", "scala"), _t("Kotlin", "kotlin"), _t("VBA", "vba"),
    # --- analytics / BI
    _t("Excel", "microsoft excel", "ms excel", "advanced excel", "excel", nfb=("in", "at", "as", "on")),
    _t("Power BI", "power bi", "powerbi", "power-bi"), _t("Tableau", "tableau"),
    _t("Looker", "looker", "looker studio"), _t("Qlik", "qlik", "qlikview", "qlik sense"),
    _t("Google Sheets", "google sheets"), _t("Google Analytics", "google analytics"),
    _t("SAS", "sas"), _t("SPSS", "spss"), _t("Alteryx", "alteryx"), _t("DAX", "dax"), _t("Power Query", "power query"),
    _t("Data visualization", "data visualization", "data visualisation", "dashboard", "dashboards"),
    _t("Statistics", "statistics", "statistical analysis", "statistical"),
    _t("A/B testing", "a/b testing", "a/b test", "ab testing", "experimentation"),
    _t("Forecasting", "forecasting"),
    # --- data engineering / ML
    _t("Machine learning", "machine learning"), _t("Deep learning", "deep learning"),
    _t("NLP", "nlp", "natural language processing"), _t("Pandas", "pandas"), _t("NumPy", "numpy"),
    _t("Scikit-learn", "scikit-learn", "sklearn", "scikit learn"), _t("TensorFlow", "tensorflow"),
    _t("PyTorch", "pytorch"), _t("Spark", "spark", "pyspark", "apache spark"), _t("Hadoop", "hadoop"),
    _t("Kafka", "kafka"), _t("Airflow", "airflow"), _t("dbt", "dbt"), _t("Snowflake", "snowflake"),
    _t("BigQuery", "bigquery"), _t("Redshift", "redshift"), _t("Databricks", "databricks"),
    _t("ETL", "etl", "elt", "data pipelines", "data pipeline"),
    _t("Data warehousing", "data warehouse", "data warehouses", "data warehousing"),
    _t("Data modeling", "data modeling", "data modelling"),
    # --- databases
    _t("PostgreSQL", "postgresql", "postgres"), _t("MySQL", "mysql"), _t("Oracle", "oracle"),
    _t("SQL Server", "sql server", "mssql"), _t("MongoDB", "mongodb"), _t("NoSQL", "nosql"),
    _t("Redis", "redis"), _t("Elasticsearch", "elasticsearch"),
    # --- web / backend
    _t("React", "react.js", "reactjs", "react js", "react", nfb=("to", "quickly", "in")),
    _t("Node.js", "node.js", "nodejs", "node js"), _t("Angular", "angular"), _t("Vue", "vue.js", "vuejs", "vue"),
    _t("Django", "django"), _t("Flask", "flask"), _t("FastAPI", "fastapi"),
    _t("Spring", "spring boot", "springboot", "spring framework"),
    _t("REST APIs", "rest api", "rest apis", "restful"), _t("Microservices", "microservices"),
    # --- cloud / devops
    _t("AWS", "aws", "amazon web services"), _t("Azure", "azure"), _t("GCP", "gcp", "google cloud"),
    _t("Docker", "docker"), _t("Kubernetes", "kubernetes", "k8s"), _t("Terraform", "terraform"),
    _t("CI/CD", "ci/cd", "ci cd", "continuous integration"), _t("Git", "git", "github", "gitlab"),
    _t("Linux", "linux"),
    # --- business systems / engineering tools
    _t("SAP", "sap"), _t("Salesforce", "salesforce"), _t("Jira", "jira"),
    _t("AutoCAD", "autocad"), _t("SolidWorks", "solidworks"), _t("MATLAB", "matlab"), _t("Revit", "revit"),
    _t("Six Sigma", "six sigma"),
    # --- professional skills
    _p("Communication", "communication", "communication skills", "communicate effectively"),
    _p("Stakeholder management", "stakeholder management", "stakeholders", "stakeholder"),
    _p("Problem solving", "problem solving", "problem-solving"),
    _p("Leadership", "leadership"), _p("Teamwork", "teamwork", "team player", "collaboration", "collaborate", "collaborative"),
    _p("Project management", "project management"), _p("Time management", "time management"),
    _p("Critical thinking", "critical thinking"),
    _p("Analytical skills", "analytical skills", "analytical thinking", "analytical"),
    _p("Attention to detail", "attention to detail", "detail-oriented", "detail oriented"),
    _p("Presentation skills", "presentation skills", "presentations", "presentation"),
    _p("Negotiation", "negotiation"), _p("Customer service", "customer service", "customer focus"),
    _p("Adaptability", "adaptability", "adaptable"), _p("Mentoring", "mentoring", "mentor"),
    _p("Agile", "agile", "scrum"), _p("Decision making", "decision making", "decision-making"),
    _p("Strategic thinking", "strategic thinking", "strategic planning"),
)
