"""Stream and validate per-VBlank xemu NV2A summaries."""
import argparse
import json
from pathlib import Path


COUNTERS = ["dispatches", "words", "kelvin", "arrays", "vertices", "indices",
            "inlineWords", "merged", "draws", "clears", "flips", "blits", "unhandled"]
FRAME_KEYS = set(COUNTERS + ["event", "frame", "virtualNs", "totalDispatches",
                            "totalWords", "totalDraws"])


def unique_object(pairs: list) -> dict:
    """Reject duplicate keys, including repeated counters."""
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("duplicate key")
    return row


def check_frame(row: dict, totals: dict) -> None:
    """Cross-check the NV2A dispatch partition and independent cumulative counters."""
    if set(row) != FRAME_KEYS or row["frame"] != totals["frames"] + 1:
        raise ValueError("unexpected fields or frame number")
    if row["frame"] > 100000 or not totals["lastVirtualNs"] <= row["virtualNs"] < 1 << 63:
        raise ValueError("frame budget exceeded or virtual clock regressed")
    if row["kelvin"] + row["unhandled"] + row["blits"] > row["dispatches"]:
        raise ValueError("dispatch categories exceed total")
    if row["arrays"] + row["clears"] + row["flips"] > row["kelvin"]:
        raise ValueError("Kelvin categories exceed total")
    if row["merged"] > row["arrays"] or not row["arrays"] <= row["vertices"] <= 256 * row["arrays"]:
        raise ValueError("invalid DRAW_ARRAYS range")
    if row["words"] < row["dispatches"] + 4 * row["merged"]:
        raise ValueError("insufficient consumed words")
    if (row["indices"] + 1) // 2 + row["inlineWords"] > row["words"]:
        raise ValueError("invalid element or inline word count")
    if (not row["dispatches"] and row["words"]) or (not row["kelvin"] and
                                                     (row["indices"] or row["inlineWords"])):
        raise ValueError("payload without dispatch")
    for key in COUNTERS:
        totals[key] += row[key]
    for key in ["dispatches", "words", "draws"]:
        if totals[key] != row["total" + key.capitalize()]:
            raise ValueError(f"inconsistent cumulative {key}")
    totals["frames"] += 1
    totals["activeFrames"] += int(bool(row["dispatches"] or row["draws"]))
    totals["drawFrames"] += int(bool(row["draws"]))
    totals["lastVirtualNs"] = row["virtualNs"]


def validate(path: Path, partial: bool = False) -> dict:
    """Accept only complete frame rows. Partial mode permits an absent exit seal."""
    totals = dict.fromkeys(COUNTERS, 0)
    totals.update(frames=0, lastVirtualNs=0, activeFrames=0, drawFrames=0, complete=False)
    with path.open("rb") as stream:
        for number, line in enumerate(iter(lambda: stream.readline(2048), b""), 1):
            try:
                if totals["complete"] or not line.endswith(b"\n"):
                    raise ValueError("data after end or incomplete record")
                row = json.loads(line.decode("ascii"), object_pairs_hook=unique_object)
                if number == 1:
                    if row != dict(event="start", schema="helworks.xbox.nv2a.v1"):
                        raise ValueError("wrong schema")
                    continue
                if not isinstance(row, dict) or any(type(v) is not int or not 0 <= v < 1 << 64
                                                   for k, v in row.items() if k != "event"):
                    raise ValueError("invalid counter type or range")
                if row["event"] == "frame":
                    check_frame(row, totals)
                elif row == dict(event="end", frames=totals["frames"], words=totals["words"],
                                 dispatches=totals["dispatches"], draws=totals["draws"]):
                    totals["complete"] = True
                else:
                    raise ValueError("bad seal, unexpected event or capture limit")
            except (ValueError, TypeError, KeyError) as error:
                raise ValueError(f"record {number}: {error}") from error
    if not totals["complete"] and not partial:
        raise ValueError("missing end record")
    if not totals["frames"] or not totals["dispatches"]:
        raise ValueError("no NV2A dispatch activity")
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--partial", action="store_true", help="permit a missing process exit seal")
    options = parser.parse_args()
    try:
        print(json.dumps(validate(options.log, options.partial), sort_keys=True))
    except (OSError, ValueError) as failure:
        parser.error(str(failure))
