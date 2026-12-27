"""Serve a disposable simulator benchmark on loopback. Run after test-ios-app."""

import os
import plistlib
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

from scripts.synthetic import populate

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = "com.henrydeutsch.mediumthatisntslop.benchmark"
ARTIFACTS = ROOT / "test-artifacts/phase2"


def sim(*args):
    subprocess.run(["xcrun", "simctl", *args], check=True)


def main():
    source = ROOT / ".build-simulator/Build/Products/Debug-iphonesimulator/App.app"
    if not source.is_dir():
        raise SystemExit("Run test-ios-app first")
    ARTIFACTS.mkdir(exist_ok=True, parents=True)
    app = ARTIFACTS / "Benchmark.app"
    shutil.copytree(source, app, dirs_exist_ok=True, symlinks=True)
    plist = app / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info.update(CFBundleIdentifier=BUNDLE, CFBundleDisplayName="Reader Bench")
    plist.write_bytes(plistlib.dumps(info))
    shutil.copyfile(Path(__file__).with_name("benchmark.js"), app / "public/app.js")
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
    populate()
    env = dict(os.environ, SHARED_SECRET=secrets.token_urlsafe(32))
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            "8792",
            "--host",
            "127.0.0.1",
            "--no-access-log",
            "--log-level",
            "error",
        ],
        env=env,
    )
    device = os.environ.get("SIMULATOR_UDID", "booted")
    try:
        for _ in range(60):
            try:
                if httpx.get("http://127.0.0.1:8792/healthz").is_success:
                    break
            except httpx.ConnectError:
                time.sleep(0.1)
        if server.poll() is not None:
            raise RuntimeError("Test server unavailable")
        sim("install", device, str(app))
        sim("launch", "--terminate-running-process", device, BUNDLE)
        time.sleep(21)
        sim("io", device, "screenshot", str(ARTIFACTS / "library-10000.png"))
    finally:
        server.terminate()
        server.wait()
        sim("terminate", device, BUNDLE)
        sim("uninstall", device, BUNDLE)


if __name__ == "__main__":
    main()
