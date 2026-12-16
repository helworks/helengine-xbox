"""Check the producer and independent reviewers against the same 28 observations."""
import argparse
import ast
from dataclasses import dataclass
from pathlib import Path
import runpy


def read_plan(path):
    """Load only the standalone itinerary from the producer, without an emulator."""
    tree = ast.parse(path.read_bytes())
    tree.body = [node for node in tree.body if
                 isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in {"Action", "plan"}
                 or isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                 and node.targets[0].id in {"ERRORS", "SAVE"}]
    scope = dict(dataclass=dataclass, S=2944, C=3004, D=3124)
    exec(compile(tree, str(path), "exec"), scope)
    return list(scope["plan"]())


def test(root):
    """Require unchanged lifecycle checks and reject mismatched controller responses."""
    actions = read_plan(root / "pair-20261215/guest/collect.py")
    guest = runpy.run_path(str(root / "record-review-20261215/guest_audit.py"))
    post = runpy.run_path(str(root / "post-20261215/checks.py"))
    for branch, expected in [("A", 24), ("B", 4)]:
        actual = [(a.name, a.tool, a.params, a.frame) for a in actions
                  if a.branch == branch and a.tool != "stop"]
        if len(actual) != expected or actual != list(guest["itinerary"](branch)):
            raise ValueError("Inconsistent producer and reviewer itinerary")
    taps = {3004: (2944, "up", 30), 3124: (3004, "right", 42)}
    checked = 0
    for action in actions:
        if action.tool != "tap" or action.frame not in taps:
            continue
        before, key, duration = taps[action.frame]
        reply = dict(tapped=[key], state="frozen", press_frames=duration,
                     after_frames=action.frame-before-duration)
        row = dict(method="tap", params=action.params, response=reply,
                   failed=False, target=action.frame)
        for fn, args in [
            (guest["receipt"], ("tap", before, action.frame, reply, None, None)),
            (post["operation"], (action.name, row, before, None, None, None))
        ]:
            fn(*args)
            reply["tapped"] = ["a"]
            try:
                fn(*args)
            except ValueError:
                reply["tapped"] = [key]
            else:
                raise ValueError("Wrong camera input accepted")
        checked += 1
    if checked != 6:
        raise ValueError("Missing camera inputs")
    print("28 observations, 6 camera inputs, 12 negative checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path)
    test(parser.parse_args().kit)
