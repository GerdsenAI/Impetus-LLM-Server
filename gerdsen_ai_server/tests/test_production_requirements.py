"""Production pins used by the Linux Dockerfile must stay installable off macOS.

The Docker image (`python:3.13-slim`) runs `pip install -r requirements_production.txt`.
mlx-metal 0.31.0 publishes only macosx_*_arm64 wheels, so it must stay Darwin/ARM-gated
without dropping the CVE pin from PR #13.
"""

from pathlib import Path

import pytest

REQ_PATH = Path(__file__).resolve().parents[1] / "requirements_production.txt"


def _requirement_lines() -> list[str]:
    lines = []
    for raw in REQ_PATH.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if stripped and not stripped.startswith("#"):
            lines.append(stripped)
    return lines


def test_mlx_metal_keeps_cve_pin_and_darwin_arm64_marker():
    """mlx-metal==0.31.0 must remain pinned and skipped on linux/amd64."""
    metal = [line for line in _requirement_lines() if line.startswith("mlx-metal")]
    assert metal == [
        'mlx-metal==0.31.0; sys_platform == "darwin" and platform_machine == "arm64"',
    ]


def test_menu_bar_pins_are_darwin_only():
    """pyobjc has no Linux wheels; leaving it un-marked fails after mlx-metal is skipped."""
    lines = {line.split(";")[0].strip(): line for line in _requirement_lines()}
    assert lines["rumps==0.4.0"].endswith('; sys_platform == "darwin"')
    assert lines["pyobjc-core==11.1"].endswith('; sys_platform == "darwin"')
    assert lines["pyobjc-framework-Cocoa==11.1"].endswith('; sys_platform == "darwin"')


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({"sys_platform": "linux", "platform_machine": "x86_64"}, False),
        ({"sys_platform": "linux", "platform_machine": "aarch64"}, False),
        ({"sys_platform": "darwin", "platform_machine": "x86_64"}, False),
        ({"sys_platform": "darwin", "platform_machine": "arm64"}, True),
    ],
)
def test_mlx_metal_marker_matches_apple_silicon_macos_only(environment, expected):
    pytest.importorskip("packaging")
    from packaging.requirements import Requirement

    metal = next(line for line in _requirement_lines() if line.startswith("mlx-metal"))
    req = Requirement(metal)
    assert req.specifier.contains("0.31.0", prereleases=True)
    assert req.marker is not None
    assert req.marker.evaluate(environment) is expected
