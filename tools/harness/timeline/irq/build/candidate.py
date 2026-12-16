"""Qualify the historical candidate and relink the same Timeline change to the IRQ stack."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,"/harness/timeline/candidate")
from gate import approve,file_sha,require

ORIGINAL = Path("/original")
OUTPUT = Path("/out/candidate")


def preflight():
    """Bind the candidate to the exact reviewed evidence and unmodified Timeline diff."""
    manifest = ORIGINAL/"build.json"
    require(file_sha(manifest)=="54abcb46f6395b9aa712cc35d87c080b7b829505e585d08a3d086475c3edd487","original manifest")
    receipt = json.loads(manifest.read_bytes())
    pins = approve(Path("/proofs"),"9fab3bf6ec106e4061b4ddbef3b4d2353fd535f644da986e3c9d4d84f35b0b17",
                   "c1df54bc067f3c70e75afe4d865eafa17cf949822717703bb10e8ac7e47ef405")
    require(receipt["proofs"]==pins and receipt["diff"]==file_sha(ORIGINAL/"candidate.diff"),"proofs or diff")
    return receipt


def build():
    """Keep the plain server and produce a second tested binary for private Timeline runs."""
    receipt = preflight()
    from patch import stack, previous, apply_patch
    require(receipt["stack"]==previous,"wrong baseline")
    OUTPUT.mkdir()
    shutil.copyfile(ORIGINAL/"candidate.diff",OUTPUT/"candidate.diff")
    apply_patch(Path.cwd(),OUTPUT/"candidate.diff")
    for name,options in [("test",["test","timeline"]),("build",["build","--bin","emucap-mcp"])]:
        with (OUTPUT/(name+".log")).open("xb") as log:
            subprocess.run(["cargo",*options,"--release","--frozen","-j4"],stdout=log,
                           stderr=subprocess.STDOUT,check=True)
    require("timeline_blocked_adapters ... ok" in (OUTPUT/"test.log").read_text(),"missing test")
    binary = OUTPUT/"emucap-mcp"
    shutil.copyfile("target/release/emucap-mcp",binary)
    data = binary.read_bytes()
    require(stack(28).encode() in data and previous.encode() not in data and
            file_sha(binary)!=file_sha(OUTPUT.parent/"emucap-mcp"),"stale server")
    receipt.update(stack=stack(28),server=file_sha(binary),tests=file_sha(OUTPUT/"test.log"),
                   build=file_sha(OUTPUT/"build.log"))
    (OUTPUT/"build.json").write_text(json.dumps(receipt,sort_keys=True)+"\n")
    print(file_sha(OUTPUT/"build.json"))


if __name__=="__main__":
    if sys.argv[1]=="gate":
        preflight()
    elif sys.argv[1]=="build":
        build()
    else:
        raise ValueError("unknown step")
