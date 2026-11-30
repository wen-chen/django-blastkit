"""Django settings for the blastkit test suite."""

import os
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

# BLAST databases are built here at the start of the test session (see conftest.py).
TEST_WORK_DIR = Path(tempfile.mkdtemp(prefix="blastkit-tests-"))
TEST_DB_DIR = TEST_WORK_DIR / "db"

SECRET_KEY = "blastkit-tests-not-secret"
DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
USE_TZ = True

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
]

ROOT_URLCONF = "tests.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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

if os.environ.get("BLASTKIT_TEST_POSTGRES"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "blastkit"),
            "USER": os.environ.get("POSTGRES_USER", "postgres"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "postgres"),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

STATIC_URL = "/static/"

BLASTKIT = {
    "BLAST_BIN_DIR": os.environ.get("BLASTKIT_TEST_BLAST_BIN_DIR", ""),
    "JOB_BACKEND": "inline",
    "JOB_DIR": TEST_WORK_DIR / "jobs",
    "TIMEOUT": 20,
    "DATABASES": [
        {
            "key": "nucl",
            "title": "Synthetic transcripts",
            "path": TEST_DB_DIR / "nucl",
            "type": "nucleotide",
            "hit_url": "/transcript/{id}/",
            "example": DATA_DIR / "query_nucl.fa",
            "default": True,
        },
        {
            "key": "prot",
            "title": "Synthetic proteins",
            "path": TEST_DB_DIR / "prot",
            "type": "protein",
            "example": DATA_DIR / "query_prot.fa",
        },
        {
            "key": "dup",
            "title": "Duplicate IDs (no -parse_seqids)",
            "path": TEST_DB_DIR / "dup",
            "type": "nucleotide",
            "hit_url": "/detail/{title_words[1]}",
        },
    ],
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"null": {"class": "logging.NullHandler"}},
    "loggers": {"blastkit": {"handlers": ["null"], "level": "DEBUG", "propagate": True}},
}
