from hypothesis import assume, given, settings
from hypothesis import strategies as st

from entity_reconciliation.models import TaxIdentifier
from entity_reconciliation.normalization import (
    NameNormalizationPolicy,
    normalize_name,
    normalize_tax_identifier,
)


@settings(max_examples=300, derandomize=True, deadline=None)
@given(st.text())
def test_name_normalization_is_idempotent(value: str) -> None:
    policies = (
        NameNormalizationPolicy(),
        NameNormalizationPolicy(
            legal_suffixes=("ltd", "co ltd", "inc"),
        ),
        NameNormalizationPolicy(
            unicode_form="NFC",
            strip_diacritics=True,
        ),
    )

    for policy in policies:
        normalized = normalize_name(value, policy)
        assert normalize_name(normalized, policy) == normalized


@settings(max_examples=300, derandomize=True, deadline=None)
@given(st.text())
def test_tax_normalization_is_idempotent(value: str) -> None:
    assume(bool(value.strip()))

    result = normalize_tax_identifier(
        TaxIdentifier(value, "EXAMPLE"),
    )

    if result is not None:
        repeated = normalize_tax_identifier(
            TaxIdentifier(result.value, result.namespace),
        )

        assert repeated == result
        assert result.namespace == "EXAMPLE"
