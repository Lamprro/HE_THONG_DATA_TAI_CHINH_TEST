"""Redirects are followed only within the hosts a source is known to use."""
import httpx


def only_hosts(*hosts: str) -> dict:
    """httpx event hooks that stop a request, including a redirected one, before it leaves these hosts or their default port."""
    def check(request: httpx.Request) -> None:
        if request.url.scheme not in ("http", "https") or request.url.host not in hosts or request.url.port:
            raise ValueError("Source redirected to a host outside its allowed list")

    return {"request": [check]}
