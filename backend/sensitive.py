"""从任务主体字段统一组装共享脱敏敏感值，保留去重顺序。"""
from backend.cloud import SensitiveValues


def sensitive_values_for(*values: object) -> SensitiveValues:
    return SensitiveValues(
        parties=tuple(dict.fromkeys(
            value for value in values if isinstance(value, str) and value
        )),
        empty_categories_verified=True,
    )


def review_sensitive_values(review) -> SensitiveValues:
    return sensitive_values_for(
        review.party_a, review.party_b, review.party_a_role, review.party_b_role,
    )
