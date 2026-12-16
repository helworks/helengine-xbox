"""Read-only static audit of the published xemu package, independent of the remote build."""
import hashlib
import json
from pathlib import Path
import sys

from setup import HARNESS, IMAGE, OUTPUT


def digest(path):
    """Stream large Linux executables without loading them for execution."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(root):
    """Check all seven artifacts and match the manifest, sidecar and embedded lock."""
    identity = root / "identity.json"
    data = json.loads(identity.read_bytes())
    files = data["sha256"]
    expected = {"xemu", "emucap-mcp", "emucap-xemu-bridge", "emucap-xemu-build.json",
                "upstream.lock", "0028-helworks-io.patch", "0029-helworks-tuning.patch"}
    if set(files) != expected or any(digest(root / f) != files[f] for f in expected):
        raise ValueError("package file hash mismatch")
    if digest(HARNESS / "xemu-io.patch") != files["0028-helworks-io.patch"]:
        raise ValueError("different I/O patch")
    lock = dict(line.split("=", 1) for line in (root / "upstream.lock").read_text().splitlines())
    meta = json.loads((root / "emucap-xemu-build.json").read_bytes())
    if meta["binary_sha256"] != files["xemu"] or meta["patchset_sha256"] != data["patchset_sha256"]:
        raise ValueError("incorrect native identity")
    for field, key in (("upstream", "REPO"), ("commit", "COMMIT"), ("tag", "TAG"),
                       ("host_api", "HOST_API"), ("patchset_sha256", "PATCHSET_SHA256")):
        if str(meta[field]) != lock["XEMU_" + key]:
            raise ValueError("inconsistent lock " + field)
    server = (root / "emucap-mcp").read_bytes()
    if data["patchset_sha256"].encode() not in server or data["build"].encode() not in server:
        raise ValueError("mismatched MCP")
    return dict(image=IMAGE, identity_sha256=digest(identity), patchset_sha256=data["patchset_sha256"])


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT), indent=2))
