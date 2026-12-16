"""Verify host, bridge and MCP identities before publication."""
import hashlib
import json
from pathlib import Path
import shutil
from patch import lock, patches, previous, stack, tree


def digest(path):
    """Hash large artifacts without reading the whole image into Python."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    """Reject an old native host or an MCP linked against any other patch stack."""
    out = Path("/out")
    stage = Path("/tmp/candidate")
    binary = tree / "build/qemu-system-i386"
    server = Path("target/release/emucap-mcp")
    bridge = stage / "emucap-xemu-bridge"
    sidecar = stage / "dist/emucap-xemu-build.json"
    metadata = json.loads(sidecar.read_bytes())
    patchset = stack(29)
    if metadata["patchset_sha256"] != previous or metadata["binary_sha256"] == digest(binary):
        raise ValueError("unexpected native identity")
    if digest(bridge) != "e6ed7608a6d59450f15dd010cf00be0fe4b7523b7cd22ae14ef71efab7767a8c":
        raise ValueError("unexpected bridge")
    data = server.read_bytes()
    if patchset.encode() not in data or previous.encode() in data or b"d1d301c-dirty" not in data:
        raise ValueError("MCP identity")
    data = binary.read_bytes()
    for marker in (b"HELWORKS_IO_MODE", b"HELWORKS_XBOX_CPU", b"HELWORKS_XBOX_RAM", b"HELWORKS_XBOX_TRACE"):
        if marker not in data:
            raise ValueError(marker)
    metadata.update(binary_sha256=digest(binary), patchset_sha256=patchset)
    sidecar.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    files = {"xemu": binary, "emucap-mcp": server, "emucap-xemu-bridge": bridge,
             sidecar.name: sidecar, lock.name: lock}
    files.update({p.name: p for p in patches.glob("002[89]-*.patch")})
    hashes = {}
    for name, source in files.items():
        hashes[name] = digest(source)
        shutil.copyfile(source, out / name)
        if digest(out / name) != hashes[name]:
            raise ValueError(name)
    info = dict(build="d1d301c-dirty", patchset_sha256=patchset, sha256=hashes)
    (out / "identity.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
    print(digest(out / "identity.json"))


if __name__ == "__main__":
    main()
