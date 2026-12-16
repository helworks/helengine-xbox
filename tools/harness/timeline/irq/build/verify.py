"""Check a completed IRQ host, both pinned servers and the qualified Timeline patch."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"candidate"))
from gate import approve, file_sha, require

ORIGINAL = "4fd788f0e593fe9d0cd8af86ef7a59fcd1b2bf4fd58f7ab6a612675cd6ce6389"


def verify(root):
    """Reject old binaries, unbound stacks and cross-copying a candidate from a different build."""
    info = json.loads((root/"identity.json").read_bytes())
    stack = info["patchset_sha256"]
    files = info["sha256"]
    names = {"xemu","emucap-mcp","emucap-xemu-bridge","emucap-xemu-build.json",
             "upstream.lock","0028-helworks-irq.patch"}
    require(names==set(files) and stack!=ORIGINAL,"wrong adapter artifacts")
    for name,digest in files.items():
        require(file_sha(root/name)==digest,name)
    metadata = json.loads((root/"emucap-xemu-build.json").read_bytes())
    require(metadata["binary_sha256"]==files["xemu"] and metadata["patchset_sha256"]==stack
            and metadata["host_api"]==4 and metadata["commit"]=="fc24584ce88f0915ad7f04775bb7712c2e3f49ee"
            and metadata["tag"]=="v0.8.136" and stack in (root/"upstream.lock").read_text(),"xemu metadata")
    binary = (root/"xemu").read_bytes()
    require(b"HELWORKS_IO_MODE" not in binary and b"HELWORKS_XBOX_" not in binary,"tuning enabled")
    require(files["emucap-xemu-bridge"]=="e6ed7608a6d59450f15dd010cf00be0fe4b7523b7cd22ae14ef71efab7767a8c","bridge")
    candidate = root/"candidate"
    receipt = json.loads((candidate/"build.json").read_bytes())
    pins = approve(root.parent/"prerequisites-20261216",
                   "9fab3bf6ec106e4061b4ddbef3b4d2353fd535f644da986e3c9d4d84f35b0b17",
                   "c1df54bc067f3c70e75afe4d865eafa17cf949822717703bb10e8ac7e47ef405")
    require(receipt["proofs"]==pins and receipt["stack"]==stack and
            receipt["diff"]=="b84d793ae98d6c8b9cc0b7bf7430d60bc8f8147c58774b11b757caf9d0602a51","candidate")
    for key,name in (("server","emucap-mcp"),("diff","candidate.diff"),("tests","test.log"),("build","build.log")):
        require(file_sha(candidate/name)==receipt[key],key)
    require(receipt["server"]!=files["emucap-mcp"],"identical servers")
    for server in (root/"emucap-mcp",candidate/"emucap-mcp"):
        data = server.read_bytes()
        require(stack.encode() in data and ORIGINAL.encode() not in data,"stale server")
    print(json.dumps(dict(host=files["xemu"],stack=stack,server=files["emucap-mcp"],
                          timeline=receipt["server"],pin=file_sha(candidate/"build.json"))))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    verify(parser.parse_args().root)
