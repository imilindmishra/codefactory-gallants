"""Shared fixtures for the factory's own tests."""

import pytest

from factory.evidence import provenance


@pytest.fixture
def clean_identity(monkeypatch):
    """Evidence written in a test is stamped as made by a clean commit, so tests of staleness
    logic do not depend on whether the developer's tree is dirty (since 4.19 dirty evidence
    never counts)."""
    ident = {"factory_commit": "c" * 40, "factory_source_sha256": provenance.source_sha256()}
    monkeypatch.setattr(provenance, "factory_identity", lambda repo=None: dict(ident))
    return ident
