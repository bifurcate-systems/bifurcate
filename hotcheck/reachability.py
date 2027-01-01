"""Exercise the shipped console against a disposable instance, once per action recipe."""

import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, unquote

import requests
import schemathesis
import uvicorn
from playwright.sync_api import expect, sync_playwright
from schemathesis.core.transport import Response


def check_inventory(paths, actions, steps):
    backend = {
        (m.upper(), path)
        for path, ops in paths.items()
        for m in ops
        if m in "get post put patch delete head options trace".split()
    }
    ui = {(a["method"], a["path"]) for a in actions.values()}
    tested = {s["action"] for s in steps}
    assert backend and backend == ui, backend ^ ui
    assert tested == set(actions), tested ^ set(actions)


def check_views(paths):
    def normalized(path):
        return re.sub(r"\{[^}]+\}", "{}", path)

    known = {
        (method.upper(), normalized(path))
        for path, ops in paths.items()
        for method in ops
    }
    for view, prefix in [("index", "/api/v1"), ("trace", "")]:
        source = Path(f"app/static/{view}.html").read_text()
        assert len(re.findall(r"\bfetch\s*\(", source)) == 1, "Use the page API helper"
        for call in re.finditer(r"(?<!function )\bapi\s*\(\s*", source):
            expr = source[call.end() :]
            match = re.match(
                r"""(['"`])(.+?)\1\s*(\)|,\s*\{\s*method:\s*['"]([A-Z]+)['"])""", expr
            )
            assert match, expr[:90]
            path = re.sub(r"\$\{[^}]+\}", "{}", match[2])
            key = (match[4] or "GET", prefix + path)
            assert key in known, key


def resolve(value, refs):
    if isinstance(value, dict):
        return {k: resolve(v, refs) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, refs) for v in value]
    if isinstance(value, str) and value.startswith("$"):
        return refs[value[1:]]
    return value


def exercise(page, schema, action, step):
    path, method = action["path"], action["method"]
    page.select_option("#operation", step.pop("action"))
    body = step.pop("body", None)
    params = {key: step.pop(key) for key in re.findall(r"{([^}]+)}", path)}
    for key, value in {
        **params,
        **step,
        **{"body." + k: v for k, v in (body or {}).items()},
    }.items():
        page.locator(f'[name="{key}"]').fill(
            value if isinstance(value, str) else json.dumps(value)
        )
    with page.expect_response(lambda r: r.request.resource_type == "fetch") as event:
        page.get_by_role("button", name=action["label"], exact=True).click()
    response = event.value
    url = urlsplit(response.url)
    assert unquote(url.path) == path.format(**params)
    assert dict(parse_qsl(url.query)) == {k: str(v) for k, v in step.items()}
    assert response.request.method == method
    assert response.request.post_data_json == body, (
        response.request.post_data_json,
        body,
    )
    assert response.ok, (response.status, response.text()[:300])
    payload = {} if body is None else dict(body=body, media_type="application/json")
    case = schema[path][method].Case(path_parameters=params, query=step, **payload)
    actual = Response(
        status_code=response.status,
        headers={k: [v] for k, v in response.headers.items()},
        content=response.body(),
        request=requests.Request(method, response.url, json=body).prepare(),
        elapsed=response.request.timing["responseEnd"] / 1000,
        verify=True,
    )
    case.validate_response(actual)
    expect(page.locator("#status")).to_have_text(
        f"{action['label']} · {response.status}"
    )
    assert json.loads(page.locator("#result").inner_text()) == response.json()
    return response.json()


def run(base, token):
    actions = json.loads(Path("app/static/actions.json").read_text())
    steps = json.loads(Path("hotcheck/browser.json").read_text())
    schema = schemathesis.openapi.from_url(base + "/openapi.json")
    check_inventory(schema.raw_schema["paths"], actions, steps)
    check_views(schema.raw_schema["paths"])
    now = datetime.now(timezone.utc)
    refs = {"start": (now - timedelta(minutes=1)).isoformat(), "end": now.isoformat()}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("HC_CHROMIUM"))
        page = browser.new_page(
            extra_http_headers={
                "Authorization": "Bearer " + token,
                "X-RE8CH-Tenant": "sandbox",
            },
            service_workers="block",
        )
        page.set_default_timeout(4000)
        page.route(
            "**/*",
            lambda r: (
                r.continue_() if r.request.url.startswith(base + "/") else r.abort()
            ),
        )
        page.on("pageerror", lambda error: print(error))
        page.goto(base)
        page.get_by_role("link", name="Operations").click()
        for raw in steps:
            step = resolve(raw, refs)
            save = step.pop("save", None)
            print(step["action"], flush=True)
            result = exercise(page, schema, actions[step["action"]], step)
            if save:
                refs[save] = result["id"]
        page.get_by_role("link", name="Task trace").click()
        expect(page.locator("#run")).to_be_visible()
        with page.expect_response("**/capability-tests/simulated-a2") as event:
            page.locator("#run").click()
        expect(page.locator(".hero h2")).to_have_text(
            event.value.json()["task"]["taskId"]
        )
        page.goto(base)
        page.locator("#seedDemo").click()
        expect(
            page.get_by_text(
                re.compile(r"^(Demo resources registered\.|演示资源已登记。)$")
            )
        ).to_be_visible()
        browser.close()
    print(f"{len(actions)} operations, {len(steps)} browser steps passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        os.environ["BIFURCATE_STATE_PATH"] = tmp + "/state.json"
        os.environ.pop("BIFURCATE_TENANT_CONTEXT_SECRET", None)
        os.environ["BIFURCATE_WRITE_TOKEN"] = token = secrets.token_hex(32)
        from app.main import app

        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            run(f"http://127.0.0.1:{sock.getsockname()[1]}", token)
        finally:
            server.should_exit = True
            thread.join(5)
