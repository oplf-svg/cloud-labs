"""Writes the made-up rounds that the tests of the site's stage are fed with: site/pages/fixtures/arena/.

They come out of the real parts, played in the arena without a cloud (stand_in.py), so they have the form of real ones. None of them
happened. Each names an image of forty zeros, by which the site knows them, and refuses to publish them.

  python3 made_up.py
"""

import json
import pathlib
import random
import sys
from unittest import mock

import door
from stand_in import World

FOLDER = pathlib.Path(__file__).resolve().parents[2] / "site/pages/fixtures/arena"
CASES = {
    "off": ("off", {}), "broken": ("broken", {}), "record": ("record", {}), "forged": ("forged", {}), "ten": ("ten", {}),
    "lost-off": ("off", {"healer": False}), "lost-record": ("record", {"healer": False}),
    "crowded": ("record", {"crowd": range(75, 90)}), "part-died": ("off", {"dead": {"arena-healer"}}),
}


class Watched(World):
    """Asks the door in the middle of the round too, as a visitor's page does."""

    def __init__(self, at=None, crowd=range(0), dead=(), **more):
        super().__init__(**more)
        self.crowded, self.dead, self.at, self.due, self.seen = crowd, set(dead), at, None, None

    def heal(self, function, round_):
        # The seconds are the round's, and it begins now.
        self.crowd = range(int(self.time) + self.crowded.start, int(self.time) + self.crowded.stop)
        self.due = self.at and self.time + self.at
        return super().heal(function, round_)

    def sleep(self, seconds):
        super().sleep(seconds)
        if self.due and self.time >= self.due and self.seen is None:
            self.seen = self.door("GET", "/state")[1]


def played(attack, **more):
    door.KEPT.clear()
    door.DONE.clear()
    world = Watched(**more)
    world.clock()
    world.sleep(1)
    with mock.patch("random.SystemRandom", lambda: random.Random(1)):
        name = world.start(attack)[1]["round"]
    world.run()
    if world.dead:
        world.sleep(300)
        world.clock()
    return world, name


def rounds():
    """Each made-up round, by the name of its file: as it stands in the bucket, and two as the door tells them."""
    found = {}
    for case, (attack, more) in CASES.items():
        world, name = played(attack, **more)
        found[case] = world.files[f"rounds/{name}.json"]
        if case == "off":
            found["door-off"] = world.door("GET", f"/rounds/{name}")[1]
    found["door-running"] = played("off", at=27)[0].seen
    return found


def text(value):
    """One step on a line, so that a change can be read."""
    lines = [f'  {json.dumps(name)}: ' + ("[\n" + ",\n".join(f"    {json.dumps(one)}" for one in inner) + "\n  ]" if isinstance(inner, list) and inner else json.dumps(inner)) for name, inner in value.items()]
    return "{\n" + ",\n".join(lines) + "\n}\n"


if __name__ == "__main__":
    FOLDER.mkdir(parents=True, exist_ok=True)
    for case, value in rounds().items():
        (FOLDER / f"{case}.json").write_text(text(value))
    sys.stdout.write(f"{len(CASES) + 2} rounds\n")
