"""
Flask wrapper for the application.

Runs the collectors in mock mode and serves both a rendered UI and a
JSON API. No external services are called.
"""

import importlib.util
import os
import sys
from dataclasses import asdict

from flask import Flask, jsonify, render_template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI_PATH = os.path.join(ROOT, "ticket_context.py")
MOCK_PATH = os.path.join(ROOT, "mock_data.json")

# Load the hyphen-free module by path (works regardless of cwd)
spec = importlib.util.spec_from_file_location("ticket_context", CLI_PATH)
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)

app = Flask(__name__, template_folder=os.path.join(ROOT, "web", "templates"))


def run_mock():
    cfg = tc.load_config(os.path.join(ROOT, "config.yaml"))
    mock = tc.load_mock(MOCK_PATH)
    bundle = tc.build_bundle(cfg, mock, use_mock=True)
    return (
        tc.render_text(bundle),
        tc.render_markdown(bundle),
        asdict(bundle),
        bundle.exit_code(),
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/run", methods=["POST"])
def run():
    text, markdown, data, code = run_mock()
    return jsonify({"text": text, "markdown": markdown, "bundle": data, "exit_code": code})


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
