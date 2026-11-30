"""Settings for the django-blastkit example site.

Only the BLASTKIT section needs editing for your own data.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Set DJANGO_SECRET_KEY on any server reachable by others. Generate one with:
#   python -c "import secrets; print(secrets.token_urlsafe(50))"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "change-me-example-only")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "blastkit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "example_site.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"blastkit": {"handlers": ["console"], "level": "INFO"}},
}

# --- django-blastkit -----------------------------------------------------------------

BLASTKIT = {
    # Directory containing blastn, blastp, ... (leave empty if BLAST+ is on PATH).
    "BLAST_BIN_DIR": os.environ.get("BLAST_BIN_DIR", ""),
    # "inline" runs searches inside the web request: simplest for trying things out.
    # Use "worker" and run "python manage.py blastkit_worker" for real use.
    "JOB_BACKEND": os.environ.get("BLASTKIT_JOB_BACKEND", "inline"),
    "TIMEOUT": 25,
    "DATABASES": [
        {
            "key": "transcripts",
            "title": "Example transcripts",
            "path": BASE_DIR / "blastdb" / "transcripts",
            "type": "nucleotide",
            "description": "30 synthetic transcripts (built with -parse_seqids).",
            "example": BASE_DIR / "data" / "example_nucl.fa",
            "default": True,
        },
        {
            "key": "proteins",
            "title": "Example proteins",
            "path": BASE_DIR / "blastdb" / "proteins",
            "type": "protein",
            "description": "Translations of the example transcripts.",
            "example": BASE_DIR / "data" / "example_prot.fa",
        },
    ],
}
