from importlib.metadata import version

import entity_reconciliation


def test_package_is_importable() -> None:
    assert entity_reconciliation.__name__ == "entity_reconciliation"


def test_distribution_is_installed() -> None:
    assert version("entity-reconciliation-engine") == "0.1.0.dev0"
