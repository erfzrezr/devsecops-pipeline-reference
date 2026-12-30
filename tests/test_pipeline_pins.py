"""Scanner images are pinned once in ci/images.env; GitLab CI has to repeat them.

GitLab cannot read an env file into `image:`, so this test stops the copies drifting.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PINNED = re.compile(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}")


def shared_pins() -> dict[str, str]:
    lines = (ROOT / "ci" / "images.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_every_image_is_pinned_by_tag_and_digest():
    pins = shared_pins()
    assert pins
    for name, reference in pins.items():
        assert PINNED.fullmatch(reference), name


def test_gitlab_uses_the_same_pins():
    config = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    gitlab = {k: v for k, v in config["variables"].items() if k.endswith("_IMAGE")}
    shared = shared_pins()
    assert gitlab
    assert gitlab == {name: shared.get(name) for name in gitlab}


def test_dockerfile_base_images_are_pinned():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    bases = re.findall(r"^FROM (\S+)", dockerfile, flags=re.MULTILINE)
    assert len(bases) == 2
    assert len(set(bases)) == 1
    assert PINNED.fullmatch(bases[0])
