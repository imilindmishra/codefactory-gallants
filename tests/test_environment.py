import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from factory import environment

REPO = Path(__file__).resolve().parent.parent
SHA = "ab" * 20
TOOL = "tool:1@sha256:" + "1" * 64
ADAPTER = SimpleNamespace(
    SYSTEM_PACKAGES=("pkg-a", "pkg-b"),
    COPY_FROM=((TOOL, "/bin/tool", "/usr/local/bin/tool"),),
    VALIDATION_INSTALL=("extra-tools",),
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
    assert "install -y --no-install-recommends git ca-certificates pkg-a pkg-b" in text
    assert f"COPY --from={TOOL} /bin/tool /usr/local/bin/tool\nWORKDIR /work" in text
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
    tag = environment.image_tag(cfg, environment.load_adapter(cfg))
    assert tag.startswith("factory-env-") and cfg["repo"]["base_commit"][:12] + "-" in tag


def test_validation_image_builds_on_the_shipped_one():
    text = environment.render_validation_dockerfile(config(), ADAPTER)
    assert text == (
        f"FROM {environment.image_tag(config(), ADAPTER)}\nRUN extra-tools\n"
        f"RUN {environment.LOCALE_STEP}\n"
        f"RUN {environment.effects_plugin_step()}\n"
    )
    assert environment.validation_tag(config(), ADAPTER).startswith(
        f"factory-validate-x:{SHA[:12]}-"
    )


def test_tags_change_whenever_the_dockerfile_changes():
    other = SimpleNamespace(**{**vars(ADAPTER), "SYSTEM_PACKAGES": ("pkg-a",)})
    assert environment.image_tag(config(), ADAPTER) != environment.image_tag(config(), other)
    assert environment.validation_tag(config(), ADAPTER) != environment.validation_tag(
        config(), other
    )
    assert environment.image_tag(config(), ADAPTER) == environment.image_tag(config(), ADAPTER)


def test_render_rejects_unpinned_tool_image():
    unpinned = SimpleNamespace(**{**vars(ADAPTER), "COPY_FROM": (("tool:latest", "/a", "/b"),)})
    with pytest.raises(ValueError, match="pinned by @sha256"):
        environment.render_dockerfile(config(), unpinned)


def test_annotated_tag_object_is_found_only_when_it_differs_from_the_commit():
    commit, tag_object = "c" * 40, "t" * 40
    annotated = f"{tag_object}\trefs/tags/1.0\n{commit}\trefs/tags/1.0^{{}}\n"
    assert environment.annotated_tag_object(annotated, "1.0", commit) == tag_object
    lightweight = f"{commit}\trefs/tags/1.0\n"
    assert environment.annotated_tag_object(lightweight, "1.0", commit) is None
    assert environment.annotated_tag_object("", "1.0", commit) is None


def test_docker_run_past_its_timeout_is_killed_and_removed():
    image = environment.load_config(REPO)["environment"]["base_image"]
    p = environment.docker_run(["--rm", image, "sleep", "60"], timeout=3)
    name = p.args[p.args.index("--name") + 1]
    left = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"name={name}"], capture_output=True, text=True
    ).stdout
    assert (p.returncode, left.strip()) == (124, "")
