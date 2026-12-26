"""Email integration contract. No messages leave the test process."""

from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException

from backend import auth


@pytest.mark.parametrize("kind", ["verify", "reset"])
def test_https_email(monkeypatch, kind):
    monkeypatch.setenv("RESEND_API_KEY", "test")
    monkeypatch.setenv("MAIL_FROM", "sender@example.test")
    request = httpx.Request("POST", "https://api.resend.com/emails")
    with patch.object(
        httpx, "post", return_value=httpx.Response(200, request=request)
    ) as send:
        auth.deliver("qa@example.test", kind, "123abc")
        assert send.call_args.args == (str(request.url),)
        kwargs = send.call_args.kwargs
        assert kwargs["headers"]["Authorization"] == "Bearer test"
        assert kwargs["json"]["to"] == ["qa@example.test"]
        assert kind in kwargs["json"]["text"] and "123abc" in kwargs["json"]["text"]
        send.return_value = httpx.Response(403, request=request)
        with pytest.raises(HTTPException) as exc:
            auth.deliver("qa@example.test", kind, "123abc")
        assert exc.value.status_code == 503
