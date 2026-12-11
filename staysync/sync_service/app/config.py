"""Settings, all from the environment. See .env.example."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///staysync.db")
# The address booking sites use to fetch export feeds, e.g.
# https://staysync.example.com (no trailing slash).
PUBLIC_URL = os.environ.get("STAYSYNC_PUBLIC_URL", "http://127.0.0.1:8080").rstrip("/")
WORKPEG_API = os.environ.get("WORKPEG_API", "https://api.workpeg.com").rstrip("/")
# Given privately by Workpeg when it sets this service as the peg's
# permission callback. Without it, inbound grants are refused.
PERMISSION_SECRET = os.environ.get("STAYSYNC_PERMISSION_SECRET", "")
# A Fernet key (cryptography.fernet.Fernet.generate_key()) that encrypts the
# Workpeg inbound keys at rest.
ENCRYPTION_KEY = os.environ.get("STAYSYNC_ENCRYPTION_KEY", "")
# How often every booking site's calendar is read, in seconds.
POLL_SECONDS = max(60, int(os.environ.get("STAYSYNC_POLL_SECONDS", "300")))
# Off in tests: no background thread.
RUN_WORKER = os.environ.get("STAYSYNC_RUN_WORKER", "1") == "1"
# Only for local tests against a feed on this machine.
ALLOW_PRIVATE_FEEDS = os.environ.get("STAYSYNC_ALLOW_PRIVATE_FEEDS", "0") == "1"
