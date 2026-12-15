"""Rate limits per client (spec v0.3 section 4)."""

from datetime import timedelta
from pathlib import Path

import pytest
from django.test import Client, RequestFactory
from django.utils import timezone

from blastkit import ratelimit
from blastkit.checks import check_settings
from blastkit.conf import settings as blastkit_conf
from blastkit.models import Job
from tests.test_views import post

pytestmark = pytest.mark.django_db
DATA = Path(__file__).parent / "data"


def request(addr="192.0.2.1", **meta):
    return RequestFactory().post("/", REMOTE_ADDR=addr, **meta)


def make_jobs(client, count, *, minutes_ago=0, status=Job.Status.DONE):
    created = timezone.now() - timedelta(minutes=minutes_ago)
    Job.objects.bulk_create(
        Job(
            program="blastn",
            database_key="nucl",
            query_type="nucleotide",
            client=client,
            status=status,
            created_at=created,
        )
        for _ in range(count)
    )


# -- client ids -----------------------------------------------------------------------


def test_client_address(blastkit_settings):
    assert ratelimit.client_address(request()) == "192.0.2.1"
    blastkit_settings(CLIENT_IP_HEADER="HTTP_X_FORWARDED_FOR")
    # The proxy appends the address it sees; what the client sent comes first.
    forwarded = request(HTTP_X_FORWARDED_FOR="10.9.9.9, 198.51.100.7")
    assert ratelimit.client_address(forwarded) == "198.51.100.7"
    assert ratelimit.client_address(request()) == "192.0.2.1"  # header missing


def test_client_id_is_a_hash():
    one = ratelimit.client_id(request("192.0.2.1"))
    assert len(one) == 16 and int(one, 16) >= 0
    assert one == ratelimit.client_id(request("192.0.2.1"))
    assert one != ratelimit.client_id(request("192.0.2.2"))
    assert ratelimit.client_id(request("::ffff:192.0.2.1")) == one
    # IPv6 clients usually have a whole /64 network.
    a = ratelimit.client_id(request("2001:db8:1:2::1"))
    assert a == ratelimit.client_id(request("2001:db8:1:2:ffff::9"))
    assert a != ratelimit.client_id(request("2001:db8:1:3::1"))
    assert ratelimit.client_id(request("")) == ""
    assert len(ratelimit.client_id(request("unknown"))) == 16


def test_client_id_depends_on_the_secret_key(settings):
    one = ratelimit.client_id(request())
    settings.SECRET_KEY = "another-secret-key-for-this-test-only-0123456789"
    assert ratelimit.client_id(request()) != one


# -- limits ---------------------------------------------------------------------------


def test_per_minute():
    make_jobs("c1", 9)
    make_jobs("c1", 5, minutes_ago=2)  # older than a minute
    make_jobs("c2", 10)
    ratelimit.check("c1")
    make_jobs("c1", 1)
    with pytest.raises(ratelimit.Limited, match="wait a minute") as excinfo:
        ratelimit.check("c1")
    assert 1 <= excinfo.value.retry_after <= 61
    ratelimit.check("")  # unknown client: no limits


def test_per_day(blastkit_settings):
    blastkit_settings(RATE_LIMIT={"SUBMISSIONS_PER_DAY": 3})
    make_jobs("c1", 3, minutes_ago=60)
    with pytest.raises(ratelimit.Limited, match="today") as excinfo:
        ratelimit.check("c1")
    assert 22 * 3600 < excinfo.value.retry_after <= 23 * 3600 + 1


def test_queued(blastkit_settings):
    make_jobs("c1", 2, minutes_ago=5, status=Job.Status.QUEUED)
    make_jobs("c1", 5, minutes_ago=5)  # finished
    ratelimit.check("c1")
    make_jobs("c1", 1, minutes_ago=5, status=Job.Status.RUNNING)
    with pytest.raises(ratelimit.Limited, match="3 searches waiting") as excinfo:
        ratelimit.check("c1")
    assert excinfo.value.retry_after == 30
    blastkit_settings(RATE_LIMIT={"QUEUED_PER_CLIENT": 1})
    with pytest.raises(ratelimit.Limited, match="3 searches waiting"):
        ratelimit.check("c1")
    Job.objects.filter(status=Job.Status.QUEUED).delete()
    with pytest.raises(ratelimit.Limited, match=r"1 search waiting\. Please wait for it"):
        ratelimit.check("c1")


def test_limits_off(blastkit_settings):
    make_jobs("c1", 20, status=Job.Status.QUEUED)
    blastkit_settings(RATE_LIMIT={"SUBMISSIONS_PER_MINUTE": None, "QUEUED_PER_CLIENT": None})
    ratelimit.check("c1")
    blastkit_settings(RATE_LIMIT=None)
    assert blastkit_conf.RATE_LIMIT == dict.fromkeys(
        ["SUBMISSIONS_PER_MINUTE", "SUBMISSIONS_PER_DAY", "QUEUED_PER_CLIENT"]
    )
    ratelimit.check("c1")


# -- search page ----------------------------------------------------------------------


def test_search_page(client, blastkit_settings):
    blastkit_settings(RATE_LIMIT={"SUBMISSIONS_PER_MINUTE": 2})
    for _ in range(2):
        assert post(client).status_code == 302
    jobs = list(Job.objects.all())
    assert len({job.client for job in jobs}) == 1 and len(jobs[0].client) == 16
    response = post(client)
    assert response.status_code == 429
    assert 1 <= int(response["Retry-After"]) <= 61
    content = response.content.decode()
    assert "Too many searches from your address" in content
    assert "ACGT" in content  # the form keeps the sequence
    assert Job.objects.count() == 2
    # Another address is not affected.
    assert post(Client(REMOTE_ADDR="192.0.2.99")).status_code == 302


def test_invalid_form_is_not_counted(client, blastkit_settings):
    blastkit_settings(RATE_LIMIT={"SUBMISSIONS_PER_MINUTE": 1})
    for _ in range(3):
        assert post(client, sequence="").status_code == 200
    assert post(client).status_code == 302


# -- checks ---------------------------------------------------------------------------


def errors(**values):
    return [m.msg for m in check_settings() if m.id in ("blastkit.E009", "blastkit.E010")]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ([10], "expected a dictionary or None"),
        ({"PER_MINUTE": 5}, 'Unknown keys in BLASTKIT["RATE_LIMIT"]: PER_MINUTE'),
        ({"SUBMISSIONS_PER_DAY": 0}, "must be a positive whole number, or None"),
        ({"QUEUED_PER_CLIENT": True}, "must be a positive whole number, or None"),
    ],
)
def test_check_rate_limit(blastkit_settings, value, message):
    blastkit_settings(RATE_LIMIT=value)
    found = errors()
    assert len(found) == 1 and message in found[0]


@pytest.mark.parametrize("header", ["X-Forwarded-For", "http_x_real_ip", 5])
def test_check_client_ip_header(blastkit_settings, header):
    blastkit_settings(CLIENT_IP_HEADER=header)
    assert "CLIENT_IP_HEADER" in errors()[0]


def test_checks_pass(blastkit_settings):
    assert errors() == []
    blastkit_settings(RATE_LIMIT=None, CLIENT_IP_HEADER="HTTP_X_REAL_IP")
    assert errors() == []
