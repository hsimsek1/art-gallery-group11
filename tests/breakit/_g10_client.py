import os, re, time, urllib.error, urllib.parse, urllib.request

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

_OPENER = urllib.request.build_opener(_NoRedirect)

def target_url():
    base = os.environ.get("BREAKIT_G10_URL", "").rstrip("/")
    if not base:
        return ""
    if not base.startswith(("http://127.0.0.1:", "http://localhost:")):
        raise AssertionError("BREAKIT_G10_URL must point to a local test server")
    return base

def send(base, method, path, data=None, cookies=None):
    headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in (cookies or {}).items())} if cookies else {}
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        resp = _OPENER.open(req, timeout=10)
        status, rh, text = resp.status, resp.headers, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        status, rh, text = err.code, err.headers, err.read().decode("utf-8", "replace")
    dt_ms = (time.perf_counter() - t0) * 1000.0
    jar = dict(cookies or {})
    for sc in rh.get_all("Set-Cookie") or []:
        k, v = sc.split(";", 1)[0].split("=", 1)
        if not v or "Max-Age=0" in sc or "1970" in sc:
            jar.pop(k, None)
        else:
            jar[k] = v
    return status, text, jar, dt_ms

def extract_csrf(html):
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    return m.group(1) if m else ""
