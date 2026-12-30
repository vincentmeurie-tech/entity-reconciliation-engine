import pytest

from entity_reconciliation.models import TaxIdentifier
from entity_reconciliation.normalization import (
    NameNormalizationPolicy,
    NormalizedTaxIdentifier,
    TaxNormalizationPolicy,
    normalize_name,
    normalize_tax_identifier,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        (" \t ", None),
        ("  ALPHA  TRADING ", "alpha trading"),
        ("\uff21\uff4c\uff50\uff48\uff41 Trading", "alpha trading"),
        ("\uff76\uff80\uff76\uff85", "\u30ab\u30bf\u30ab\u30ca"),
        ("A\u0301", "\u00e1"),
        ("Alpha, Trading & Co.", "alpha trading co"),
    ],
)
def test_name_normalization(
    value: str | None,
    expected: str | None,
) -> None:
    assert normalize_name(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Alpha Co., Ltd.", "alpha"),
        ("Alpha Ltd Ltd", "alpha"),
        ("Ltd Alpha", "ltd alpha"),
        ("Alpha Limited", "alpha limited"),
        ("Ltd", None),
    ],
)
def test_legal_suffixes(
    value: str,
    expected: str | None,
) -> None:
    policy = NameNormalizationPolicy(
        legal_suffixes=("ltd", "co ltd"),
    )

    assert normalize_name(value, policy) == expected


def test_name_policy_can_preserve_width_case_and_punctuation() -> None:
    policy = NameNormalizationPolicy(
        unicode_form="NFC",
        fold_case=False,
        punctuation_to_space=False,
    )

    assert normalize_name(" \uff21lpha, LTD. ", policy) == "\uff21lpha, LTD."


def test_optional_diacritic_removal() -> None:
    policy = NameNormalizationPolicy(strip_diacritics=True)

    assert normalize_name("Caf\u00e9", policy) == "cafe"


def test_tax_identifier_preserves_namespace_and_leading_zeroes() -> None:
    identifier = TaxIdentifier(" TAX-00.123 ", "EXAMPLE")

    assert normalize_tax_identifier(identifier) == NormalizedTaxIdentifier(
        value="tax00123",
        namespace="EXAMPLE",
    )


def test_missing_tax_identifier() -> None:
    assert normalize_tax_identifier(None) is None


def test_tax_identifier_with_only_separators() -> None:
    assert normalize_tax_identifier(TaxIdentifier(" - . ")) is None


def test_tax_identifier_preserves_unconfigured_separator() -> None:
    assert normalize_tax_identifier(TaxIdentifier("AB/001")) == NormalizedTaxIdentifier(
        "ab/001", None
    )


def test_configurable_tax_policy() -> None:
    policy = TaxNormalizationPolicy(
        fold_case=False,
        remove_whitespace=False,
        ignored_separators=frozenset({"/"}),
    )

    assert normalize_tax_identifier(
        TaxIdentifier("AB / 001"),
        policy,
    ) == NormalizedTaxIdentifier("AB  001", None)


def test_empty_legal_suffix_is_rejected() -> None:
    with pytest.raises(ValueError):
        NameNormalizationPolicy(legal_suffixes=(" ",))


def test_non_punctuation_tax_separator_is_rejected() -> None:
    with pytest.raises(ValueError):
        TaxNormalizationPolicy(
            ignored_separators=frozenset({"A"}),
        )


def test_invalid_unicode_form_is_rejected() -> None:
    with pytest.raises(ValueError):
        NameNormalizationPolicy(
            unicode_form="INVALID",  # type: ignore[arg-type]
        )
