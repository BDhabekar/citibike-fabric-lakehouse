"""Tests for the HTTP helper in nb_lib_common (T028): http_get_json, backoff_seconds and open_meteo_hours.

http_get_json takes the session as an argument, so these tests hand it a fake one that replays a
script of responses and errors. Sleeps are recorded, not slept, and every test runs with sockets
blocked, so a real network call would fail the test instead of quietly passing.

Contract under test: docs/sources.md §2 (timeout 30 s, up to 5 attempts, backoff 2, 4, 8, 16 s with
jitter, retry only on 429, 5xx and connection errors).
"""
import json
import socket

import pytest

FORECAST_URL = "https://example.test/v1/forecast"  # not a vl_citibike value: the scan stays clean


class FakeResponse:
    def __init__(self, status_code, body="", headers=None):
        self.status_code = status_code
        self.text = body
        self.headers = headers or {}

    def raise_for_status(self):
        raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    """Replays `script` in order: a FakeResponse is returned, an exception instance is raised."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def ok(body=None):
    return FakeResponse(200, json.dumps(body if body is not None else {"hourly": {"time": ["2026-12-09T00:00"]}}))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a real network connection")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def call(nb_lib_common, sleeps):
    def _call(session, **kwargs):
        return nb_lib_common.http_get_json(
            session, FORECAST_URL, {"past_days": 3}, sleep=sleeps.append, jitter=lambda: 0.0, **kwargs
        )

    return _call


# --------------------------------------------------------------------------- the five cases of the card


def test_success_first_time(call, sleeps):
    session = FakeSession([ok({"a": 1})])
    data, attempts, text = call(session)
    assert data == {"a": 1}
    assert attempts == 1
    assert json.loads(text) == {"a": 1}
    assert sleeps == []
    assert session.calls == [{"url": FORECAST_URL, "params": {"past_days": 3}, "timeout": 30}]


def test_503_then_success_takes_two_attempts(call, sleeps):
    session = FakeSession([FakeResponse(503), ok()])
    _data, attempts, _text = call(session)
    assert attempts == 2
    assert sleeps == [2]


def test_404_is_not_retried(call, sleeps):
    session = FakeSession([FakeResponse(404, "not found"), ok()])
    with pytest.raises(RuntimeError, match="404"):
        call(session)
    assert len(session.calls) == 1
    assert sleeps == []


def test_five_503s_raise_after_five_attempts(nb_lib_common, call, sleeps):
    session = FakeSession([FakeResponse(503)] * 5)
    with pytest.raises(nb_lib_common.HttpRetryExhausted, match="5 attempts failed, last: HTTP 503"):
        call(session)
    assert len(session.calls) == 5
    assert sleeps == [2, 4, 8, 16]  # no sleep after the last attempt


def test_timeout_then_success(call, sleeps):
    session = FakeSession([TimeoutError("read timed out"), ok()])
    _data, attempts, _text = call(session)
    assert attempts == 2
    assert sleeps == [2]


# --------------------------------------------------------------------------- edges


def test_connection_error_and_429_are_retried(call, sleeps):
    session = FakeSession([ConnectionError("reset"), FakeResponse(429), ok()])
    _data, attempts, _text = call(session)
    assert attempts == 3
    assert sleeps == [2, 4]


def test_429_retry_after_wins_when_longer(call, sleeps):
    session = FakeSession([FakeResponse(429, headers={"Retry-After": "7"}), ok()])
    call(session)
    assert sleeps == [7.0]


def test_400_is_not_retried(call):
    session = FakeSession([FakeResponse(400, "bad request")])
    with pytest.raises(RuntimeError, match="400"):
        call(session)
    assert len(session.calls) == 1


def test_body_that_is_not_json_raises_without_retry(call):
    session = FakeSession([FakeResponse(200, "<html>maintenance</html>"), ok()])
    with pytest.raises(ValueError, match="not JSON"):
        call(session)
    assert len(session.calls) == 1


def test_text_is_returned_byte_for_byte(call):
    body = '{"hourly": {"time": ["2026-12-09T00:00"]},  "note": "kept as sent"}'
    session = FakeSession([FakeResponse(200, body)])
    _data, _attempts, text = call(session)
    assert text == body


@pytest.mark.parametrize("url", ["http://example.test/x", "", None, 5])
def test_url_must_be_https(nb_lib_common, url):
    with pytest.raises(ValueError, match="url"):
        nb_lib_common.http_get_json(FakeSession([]), url)


@pytest.mark.parametrize("max_attempts", [0, -1, True, 2.0])
def test_max_attempts_is_checked(nb_lib_common, max_attempts):
    with pytest.raises(ValueError, match="max_attempts"):
        nb_lib_common.http_get_json(FakeSession([]), FORECAST_URL, max_attempts=max_attempts)


# --------------------------------------------------------------------------- backoff_seconds


@pytest.mark.parametrize("attempt,expected", [(1, 2), (2, 4), (3, 8), (4, 16)])
def test_backoff_doubles(nb_lib_common, attempt, expected):
    assert nb_lib_common.backoff_seconds(attempt) == expected


def test_backoff_adds_jitter_below_one_second(nb_lib_common):
    assert nb_lib_common.backoff_seconds(2, jitter=0.75) == 4.75
    with pytest.raises(ValueError, match="jitter"):
        nb_lib_common.backoff_seconds(2, jitter=1.0)


def test_retry_after_is_capped_and_ignored_when_shorter_or_unreadable(nb_lib_common):
    assert nb_lib_common.backoff_seconds(1, retry_after="600") == 60
    assert nb_lib_common.backoff_seconds(3, retry_after="1") == 8
    assert nb_lib_common.backoff_seconds(1, retry_after="Wed, 09 Dec 2026 10:00:00 GMT") == 2


@pytest.mark.parametrize("attempt", [0, -1, True, 1.5])
def test_backoff_attempt_is_checked(nb_lib_common, attempt):
    with pytest.raises(ValueError, match="attempt"):
        nb_lib_common.backoff_seconds(attempt)


# --------------------------------------------------------------------------- open_meteo_hours


def test_open_meteo_hours_counts_time(nb_lib_common):
    data = {"hourly": {"time": ["t1", "t2", "t3"], "temperature_2m": [1, 2, 3], "rain": [0, 0, 0]}}
    assert nb_lib_common.open_meteo_hours(data) == 3


@pytest.mark.parametrize("data", [{}, {"hourly": {}}, {"hourly": {"time": []}}, [], None])
def test_open_meteo_hours_refuses_no_hours(nb_lib_common, data):
    with pytest.raises(ValueError, match="hourly.time"):
        nb_lib_common.open_meteo_hours(data)


def test_open_meteo_hours_refuses_a_short_array(nb_lib_common):
    data = {"hourly": {"time": ["t1", "t2"], "temperature_2m": [1], "rain": [0, 0]}}
    with pytest.raises(ValueError, match="temperature_2m"):
        nb_lib_common.open_meteo_hours(data)
