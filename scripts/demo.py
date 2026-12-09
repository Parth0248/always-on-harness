"""Exercise Relay in a real browser with a fresh data directory."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TOKEN = "relay-demo-token-for-synthetic-data"
VIEWPORT = {"width": 1600, "height": 900}


@contextmanager
def running(data, port=0, runner="demo"):
    env = os.environ | {"RELAY_TOKEN": TOKEN, "PYTHONIOENCODING": "utf-8"}
    command = [sys.executable, "-m", "harness", "--data", str(data), "--port", str(port), "--runner", runner]
    with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          encoding="utf-8", text=True) as process:
        try:
            line = process.stdout.readline()
            match = re.search(r"http://127[.]0[.]0[.]1:([0-9]+)", line)
            if not match:
                raise RuntimeError("The Relay server did not start: " + line)
            yield int(match[1])
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def sign_in(page, port):
    page.goto(f"http://127.0.0.1:{port}/")
    page.get_by_label("Access token").fill(TOKEN)
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(page.get_by_role("heading", name="Operations console.")).to_be_visible()


def navigate(page, section):
    page.locator("#tabs").get_by_role("button", name=re.compile("^" + section + r"( |$)")).click()


def send(page, prompt):
    page.locator("#prompt").fill(prompt)
    page.get_by_role("button", name="Queue request").click()


def run_demo(browser, args, temp):
    video_options = {}
    if args.record:
        video_options = {"record_video_dir": args.capture, "record_video_size": VIEWPORT}
    context = browser.new_context(viewport=VIEWPORT, accept_downloads=True, **video_options)
    page = context.new_page()
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))

    def shot(name):
        if args.capture:
            page.screenshot(path=args.capture / (name + ".png"), animations="disabled")
        if args.record:
            page.wait_for_timeout(1200)

    data = temp / "demo"
    with running(data) as port:
        sign_in(page, port)
        shot("01-overview")

        navigate(page, "Memory")
        form = page.locator("#memory-form")
        form.get_by_label("Key").fill("project")
        form.get_by_label("Note").fill("Northstar release")
        form.get_by_role("button", name="Save note").click()
        expect(page.get_by_role("heading", name="project", exact=True).filter(visible=True)).to_be_visible()
        form.get_by_label("Key").fill("next step")
        form.get_by_label("Note").fill("Run cache regression tests before tagging the release.")
        form.get_by_role("button", name="Save note").click()
        expect(page.locator("#memory-list")).to_contain_text("Run cache regression tests")
        shot("02-memory")

        navigate(page, "Overview")
        send(page, "Summarize my project")
        expect(page.locator("#recent-outbox")).to_contain_text("Project brief — Northstar release.")
        shot("03-inbox-reply")
        navigate(page, "Inbox")
        expect(page.locator("#inbox-list")).to_contain_text("Done")
        shot("04-inbox")

        navigate(page, "Timers")
        form = page.locator("#timer-form")
        form.get_by_label("Timer name").fill("Release check-in")
        form.get_by_label("Request").fill("Summarize my project")
        form.get_by_label("First run (seconds)").fill("10")
        form.get_by_role("button", name="Save timer").click()
        expect(page.locator("#timer-list")).to_contain_text("Release check-in")
        shot("05-timer")
    # Reopen the same database on the same port, while the console remains open.
    if args.record:
        expect(page.locator("#connection")).to_contain_text("Reconnecting")
        shot("06-disconnected")
    with running(data, port):
        navigate(page, "Outbox")
        expect(page.locator("#outbox-list")).to_contain_text("Scheduled check-in — Northstar release.", timeout=15000)
        shot("07-timer-reply")

        navigate(page, "Overview")
        send(page, "Draft a handoff for the cache cleanup")
        expect(page.locator("#recent-approvals")).to_contain_text("project-handoff.md")
        navigate(page, "Approvals")
        approval = page.locator("#approval-list article").first
        expect(approval).to_contain_text("# Handoff: the cache cleanup")
        expect(approval.get_by_role("button", name=re.compile("^Download"))).to_have_count(0)
        headers = {"Authorization": "Bearer " + TOKEN}
        state = context.request.get(f"http://127.0.0.1:{port}/api/state", headers=headers).json()
        artifact_url = f"http://127.0.0.1:{port}/api/artifacts/{state['approvals'][0]['id']}"
        assert context.request.get(artifact_url, headers=headers).status == 404
        shot("08-pending")

        approval.get_by_role("button", name="Approve export").click()
        expect(approval).to_contain_text("Approved")
        with page.expect_download() as downloaded:
            approval.get_by_role("button", name="Download project-handoff.md").click()
        download = downloaded.value
        assert download.suggested_filename == "project-handoff.md"
        assert download.path().read_bytes() == (
            b"# Handoff: the cache cleanup\n\nProject: Northstar release\n\n"
            b"Next step: Run cache regression tests before tagging the release."
        )
        if args.capture:
            download.save_as(args.capture / download.suggested_filename)
        shot("09-approved")

        navigate(page, "Overview")
        send(page, "Draft a handoff for the metrics experiment")
        expect(page.locator("#recent-approvals")).to_contain_text("project-handoff.md")
        navigate(page, "Approvals")
        pending = page.locator("#approval-list article").first
        expect(pending).to_contain_text("metrics experiment")
        pending.get_by_role("button", name="Deny export").click()
        expect(pending).to_contain_text("Denied")
        expect(pending.get_by_role("button", name=re.compile("^Download"))).to_have_count(0)
        shot("10-denied")

        navigate(page, "Outbox")
        expect(page.locator("#outbox-list")).to_contain_text("Denied export")
        expect(page.locator("#outbox-list")).to_contain_text("Approved export")
        shot("11-outbox")
        page.reload()
        expect(page.locator("#recent-outbox")).to_contain_text("Denied export")
        page.get_by_role("button", name="Lock console").click()
        expect(page.get_by_role("heading", name="Open your console")).to_be_visible()

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        sign_in(mobile, port)
        assert mobile.evaluate("document.documentElement.scrollWidth") == 390
        expect(mobile.get_by_role("button", name="Queue request")).to_be_visible()
        if args.capture:
            mobile.screenshot(path=args.capture / "12-mobile.png", animations="disabled")
        mobile.close()

    video = page.video
    context.close()
    if args.record:
        video.save_as(args.capture / "browser-demo.webm")
        video.delete()
    assert not failures, failures
    print("Demo passed: memory, inbox, restart recovery, timer, approval/download, denial, outbox, mobile.")


def claude_smoke(browser, args, temp):
    with running(temp / "claude", runner="claude") as port:
        page = browser.new_page(viewport=VIEWPORT)
        sign_in(page, port)
        expect(page.locator("#mode")).to_have_text("claude runner")
        send(page, "In Python, what does sum([2, 3]) return? Give a short reply only.")
        expect(page.locator("#recent-outbox")).to_contain_text(re.compile(r"\b5\b"), timeout=65000)
        if args.capture:
            page.screenshot(path=args.capture / "13-claude.png", animations="disabled")
    print("Claude SDK smoke passed: live structured reply through the same inbox and outbox.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default=None, help="Installed Chromium channel, e.g. msedge or chrome")
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--claude-smoke", action="store_true")
    args = parser.parse_args()
    if args.record and not args.capture:
        parser.error("--record requires --capture")
    if args.capture:
        args.capture = args.capture.resolve()
        args.capture.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright, TemporaryDirectory(prefix="relay-demo-") as directory:
        browser = playwright.chromium.launch(channel=args.browser)
        if args.claude_smoke:
            claude_smoke(browser, args, Path(directory))
        else:
            run_demo(browser, args, Path(directory))
        browser.close()


if __name__ == "__main__":
    main()
