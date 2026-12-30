from hypothesis import given, settings
from hypothesis import strategies as st

from entity_reconciliation.indexing import exact_candidate_pairs
from entity_reconciliation.matching import (
    MatchingPolicy,
    MatchReason,
    exhaustive_matches,
)
from entity_reconciliation.synthetic import SyntheticConfig, generate


@settings(max_examples=40, derandomize=True, deadline=None)
@given(
    seed=st.integers(min_value=0, max_value=100_000),
    include_code=st.booleans(),
    include_unscoped=st.booleans(),
)
def test_exact_index_agrees_with_exhaustive_evidence(
    seed: int,
    include_code: bool,
    include_unscoped: bool,
) -> None:
    batch = generate(
        SyntheticConfig(
            seed=seed,
            entity_count=12,
            local_entities_per_replica=2,
        )
    )

    policy = MatchingPolicy(
        threshold=100.0,
        include_business_code_matches=include_code,
        include_unscoped_tax_matches=include_unscoped,
    )

    for target in (None, batch.replicas[0]):
        exhaustive = exhaustive_matches(
            batch.reference,
            target,
            policy,
        )

        expected = {
            match.pair
            for match in exhaustive
            if match.evidence.name_exact
            or MatchReason.TAX_EXACT in match.reasons
            or MatchReason.TAX_UNSCOPED_EQUAL in match.reasons
            or MatchReason.BUSINESS_CODE_EQUAL in match.reasons
        }

        actual = set(
            exact_candidate_pairs(
                batch.reference,
                target,
                policy,
            )
        )

        assert actual == expected
