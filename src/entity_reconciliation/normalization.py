"""Configurable normalization of observed entity attributes."""

import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from entity_reconciliation.models import TaxIdentifier

type UnicodeForm = Literal["NFC", "NFKC"]


@dataclass(frozen=True, slots=True)
class NameNormalizationPolicy:
    """Transformations applied before name comparison."""

    unicode_form: UnicodeForm = "NFKC"
    fold_case: bool = True
    punctuation_to_space: bool = True
    strip_diacritics: bool = False
    legal_suffixes: tuple[str, ...] = ()
    _suffix_tokens: tuple[tuple[str, ...], ...] = field(
        default=(),
        init=False,
        repr=False,
    )

    def __post_init__(self) -> None:
        _validate_unicode_form(self.unicode_form)

        if not isinstance(self.legal_suffixes, tuple):
            raise TypeError("Legal suffixes must be a tuple.")

        suffixes: set[tuple[str, ...]] = set()

        for suffix in self.legal_suffixes:
            tokens = tuple(_normalize_name_base(suffix, self).split())

            if not tokens:
                raise ValueError("A legal suffix must not normalize to empty.")

            suffixes.add(tokens)

        ordered = tuple(sorted(suffixes, key=lambda x: (-len(x), x)))
        object.__setattr__(self, "_suffix_tokens", ordered)


@dataclass(frozen=True, slots=True)
class TaxNormalizationPolicy:
    """Conservative normalization of tax identifier values."""

    unicode_form: UnicodeForm = "NFKC"
    fold_case: bool = True
    remove_whitespace: bool = True
    ignored_separators: frozenset[str] = frozenset({"-", "."})

    def __post_init__(self) -> None:
        _validate_unicode_form(self.unicode_form)

        if not isinstance(self.ignored_separators, frozenset):
            raise TypeError("Ignored separators must be a frozenset.")

        separators: set[str] = set()

        for separator in self.ignored_separators:
            normalized = unicodedata.normalize(self.unicode_form, separator)

            if len(normalized) != 1 or not unicodedata.category(normalized).startswith("P"):
                raise ValueError("Ignored tax separators must be punctuation characters.")

            separators.add(normalized)

        object.__setattr__(self, "ignored_separators", frozenset(separators))


@dataclass(frozen=True, slots=True)
class NormalizedTaxIdentifier:
    """A normalized tax value within its observed namespace."""

    value: str
    namespace: str | None


def _validate_unicode_form(form: UnicodeForm) -> None:
    if form not in ("NFC", "NFKC"):
        raise ValueError("Unsupported Unicode normalization form.")


def _normalize_unicode(
    value: str,
    form: UnicodeForm,
    fold_case: bool,
) -> str:
    result = unicodedata.normalize(form, value)

    if fold_case:
        result = unicodedata.normalize(form, result.casefold())

    return result


def _normalize_name_base(
    value: str,
    policy: NameNormalizationPolicy,
) -> str:
    result = _normalize_unicode(
        value,
        policy.unicode_form,
        policy.fold_case,
    )

    if policy.strip_diacritics:
        decomposed = unicodedata.normalize("NFD", result)
        result = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
        result = unicodedata.normalize(policy.unicode_form, result)

    if policy.punctuation_to_space:
        result = "".join(
            " " if unicodedata.category(char).startswith("P") else char for char in result
        )

    return " ".join(result.split())


_DEFAULT_NAME_POLICY = NameNormalizationPolicy()
_DEFAULT_TAX_POLICY = TaxNormalizationPolicy()


def normalize_name(
    value: str | None,
    policy: NameNormalizationPolicy = _DEFAULT_NAME_POLICY,
) -> str | None:
    """Normalize a name without modifying its source value."""
    if value is None:
        return None

    tokens = _normalize_name_base(value, policy).split()

    while tokens:
        for suffix in policy._suffix_tokens:
            size = len(suffix)

            if len(tokens) >= size and tuple(tokens[-size:]) == suffix:
                del tokens[-size:]
                break
        else:
            break

    return " ".join(tokens) or None


def normalize_tax_identifier(
    identifier: TaxIdentifier | None,
    policy: TaxNormalizationPolicy = _DEFAULT_TAX_POLICY,
) -> NormalizedTaxIdentifier | None:
    """Normalize a tax value without inferring its namespace."""
    if identifier is None:
        return None

    value = _normalize_unicode(
        identifier.value,
        policy.unicode_form,
        policy.fold_case,
    )

    value = "".join(
        char
        for char in value
        if char not in policy.ignored_separators
        and not (policy.remove_whitespace and char.isspace())
    )

    value = _normalize_unicode(
        value,
        policy.unicode_form,
        policy.fold_case,
    )

    if not value.strip():
        return None

    return NormalizedTaxIdentifier(
        value=value,
        namespace=identifier.namespace,
    )
