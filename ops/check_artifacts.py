"""Check tracked content and actual image file lists; never print file contents."""
import argparse
import subprocess
from pathlib import PurePosixPath

ALLOWED_DOCS = {"README.md", "docs/index.md", "docs/configuration.md", "docs/api/README.md"}
BLOCKED_PARTS = {".git", ".local", "secrets", "backups", "AGENTS.md", "AGENTS.override.md"}


def forbidden(name):
    path = PurePosixPath(name.replace("\\", "/"))
    return bool(BLOCKED_PARTS.intersection(path.parts)) or any(
        (part == ".env" or part.startswith(".env.")) and part != ".env.example"
        for part in path.parts
    ) or path.suffix in {".pem", ".key", ".log"}


def check_tracked():
    names = subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0")
    bad = [name for name in names if name and disallowed_tracked(name)]
    if bad:
        raise SystemExit("Disallowed tracked paths: " + ", ".join(bad))
    print(f"Tracked content guard passed ({sum(bool(name) for name in names)} files)")


def disallowed_tracked(name):
    if forbidden(name):
        return True
    product_text = name.startswith("frontend/src/content/")
    license_text = PurePosixPath(name).name in {"LICENSE.md", "LICENCE.md", "NOTICE.md"}
    return name.endswith(".md") and name not in ALLOWED_DOCS and not product_text and not license_text


def check_image(image):
    listing = subprocess.check_output([
        "docker", "run", "--rm", "--read-only", "--network", "none",
        "--entrypoint", "find", image, "/app", "-printf", "%p\t%l\n",
    ]).decode()
    bad = []
    for line in listing.splitlines():
        path, _, target = line.partition("\t")
        if forbidden(path) or (target and forbidden(target)):
            bad.append(path)
    if bad:
        raise SystemExit("Disallowed application paths in image: " + ", ".join(bad[:20]))
    print(f"Image content guard passed: {image}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", action="append", default=[])
    args = parser.parse_args()
    check_tracked()
    for image_name in args.image:
        check_image(image_name)
