from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import environment

REPO = Path(__file__).resolve().parent.parent
SHA = "ab" * 20
ADAPTER = SimpleNamespace(
    INSTALL=("step-one --flag", "step-two"),
    VENV_BIN="venv/bin",
    ENV={"OFFLINE": "1"},
    BUILD_CHECK="smoke-test",
)


def config(**overrides):
    repo = {"adapter": "x", "url": "https://example.invalid/r", "base_commit": SHA}
    env = {"base_image": "img:1@sha256:" + "0" * 64, "workdir": "/work"}
    for key, value in overrides.items():
        (repo if key in repo else env)[key] = value
    return {"repo": repo, "environment": env}


def test_render_pins_commit_and_runs_adapter_steps_in_order():
    text = environment.render_dockerfile(config(), ADAPTER)
    assert f"ARG BASE_COMMIT={SHA}" in text
    assert "FROM img:1@sha256:" in text and "WORKDIR /work" in text
    assert text.index("RUN step-one --flag") < text.index("RUN step-two") < text.index("smoke-test")
    assert "ENV PATH=/work/venv/bin:$PATH \\\n    OFFLINE=1" in text
    # The in-image check that a judge relies on when Harbor builds the Dockerfile directly.
    assert 'test "$(git rev-parse HEAD)" = "$BASE_COMMIT"' in text
    assert 'test "$(git rev-list --all --count)" = 1' in text


@pytest.mark.parametrize(
    "commit", ["8.5.1", SHA[:12], SHA.upper(), SHA + "0"], ids=["tag", "short", "upper", "long"]
)
def test_render_rejects_anything_but_a_full_sha(commit):
    with pytest.raises(ValueError, match="full 40-hex SHA"):
        environment.render_dockerfile(config(base_commit=commit), ADAPTER)


@pytest.mark.parametrize("image", ["python:3.12-slim", "python@sha256:abc"], ids=["tag", "short"])
def test_render_rejects_unpinned_base_image(image):
    with pytest.raises(ValueError, match="pinned by @sha256"):
        environment.render_dockerfile(config(base_image=image), ADAPTER)


def test_real_config_renders_and_names_its_image():
    cfg = environment.load_config(REPO)
    text = environment.render_dockerfile(cfg, environment.load_adapter(cfg))
    assert text == environment.render_dockerfile(cfg, environment.load_adapter(cfg))
    assert environment.image_tag(cfg).endswith(":" + cfg["repo"]["base_commit"][:12])
