"""Agent regression checks with synthetic responses. No credentials or remote calls."""

import asyncio
from unittest.mock import patch

import httpx
import pytest

from backend.gemini import Gemini, Intent
from backend.language import normalize


def response(text, status=200, reason="STOP"):
    return httpx.Response(
        status,
        request=httpx.Request("POST", "https://example.invalid"),
        json={
            "candidates": [
                {"finishReason": reason, "content": {"parts": [{"text": text}]}}
            ]
        },
    )


def extract(provider):
    return asyncio.run(provider.extract("mock", "primary", "backup", "food please"))


@pytest.mark.parametrize(
    "bad",
    [
        httpx.ReadTimeout("timeout"),
        response("", 429),
        response("", 503),
        response("{bad"),
        response('{"dish":"dosa","action":"place_order"}'),
        response('{"budget":-1}'),
        response('{"quantity":true}'),
        response("{}", reason="MAX_TOKENS"),
    ],
)
def test_validated_backup(bad):
    provider = Gemini()
    with patch.object(
        httpx.AsyncClient,
        "post",
        side_effect=[bad, response('{"dish":"rasmalai","diet":"veg"}')],
    ) as post:
        intent, mode = extract(provider)
        assert intent.dish == "rasmalai" and mode == "Gemini · backup"
        assert len(post.call_args_list) == 2
        assert "primary:" in post.call_args_list[0].args[0]
        assert "backup:" in post.call_args_list[1].args[0]


def test_single_deadline_and_independent_cooldown():
    provider = Gemini()
    provider.primary_timeout = 0.01
    provider.deadline = 0.2

    async def slow(url, **kw):
        if "primary:" in url:
            await asyncio.sleep(1)
        return response('{"dish":"idli"}')

    with patch.object(httpx.AsyncClient, "post", side_effect=slow) as post:
        assert extract(provider)[0].dish == "idli"
        assert extract(provider)[0].dish == "idli"
        assert post.call_count == 3


def test_safety_block_is_final():
    with patch.object(
        httpx.AsyncClient, "post", return_value=response("", reason="SAFETY")
    ) as post:
        assert extract(Gemini()) == (Intent(), "Gemini · blocked")
        assert post.call_count == 1


def test_invalid_credentials_do_not_repeat():
    provider = Gemini()
    with patch.object(
        httpx.AsyncClient, "post", return_value=response("", 403)
    ) as post:
        assert "403" in extract(provider)[1]
        assert "retry paused" in extract(provider)[1]
        assert post.call_count == 1


@pytest.mark.parametrize(
    "message,expected",
    [
        ("पहला वाला जोड़ दो", "add first"),
        ("दूसरा वाला ऐड करो", "add second"),
        ("pehla wala add kar do", "add first"),
        ("isko do kar do", "make it two"),
        ("दो कर दो", "make it two"),
        ("cart dikhao", "show cart"),
        ("मुझे दो मसाला डोसा 700 रुपये के अंदर", "two masala dosa within 700"),
        ("mujhe dosa 300 rupaye se kam", "dosa under 300"),
        ("please add the second one!", "add the second one"),
        ("मूंगफली नहीं", "without peanut"),
        ("bina doodh", "without milk"),
    ],
)
def test_local_phrases(message, expected):
    assert normalize(message) == expected


def test_unknown_filters_preserve_allergy_guard():
    with patch.object(
        httpx.AsyncClient,
        "post",
        return_value=response(
            '{"dish":"unknown","cuisine":"Unknown","allergies":["unknown"]}'
        ),
    ):
        intent, mode = extract(Gemini())
    assert mode == "Gemini" and not intent.dish and not intent.cuisine
    assert intent.allergies == ["unknown"]
