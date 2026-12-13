from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, NamedTuple

from pydantic import BaseModel, Field

LoanType = Literal[
    "auto",
    "recreational_vehicle",
    "home_improvement",
    "personal",
    "other",
]
CustomerRating = Literal["poor", "fair", "good", "great", "excellent"]


class LoanRequest(BaseModel):
    loan_type: LoanType = Field(description="Normalized requested loan category.")
    requested_amount_usd: float | None = Field(
        description="Requested principal in USD, or null if not provided."
    )
    purpose: str = Field(description="Customer-stated use for the requested loan.")
    clarification_needed: bool = Field(
        description="Whether the type, amount, or purpose needs clarification."
    )


class LoanAccount(BaseModel):
    loan_type: str
    outstanding_balance_usd: float
    next_payment_date: str
    terms_months: int
    monthly_payment_usd: float


class OutstandingLoans(BaseModel):
    total_outstanding_balance_usd: float
    loans: list[LoanAccount]


class PolicyCriteria(BaseModel):
    criteria_found: bool
    debt_to_equity_ratio: int | None
    minimum_customer_rating: CustomerRating | None


class CustomerProfile(BaseModel):
    customer_rating: CustomerRating | None
    rating_evidence: str = Field(
        description="Internal evidence for the rating; do not include in customer-facing text."
    )


class DepositEquityCheck(BaseModel):
    check_completed: bool
    meets_minimum_equity: bool | None = None


class PolicyRule(NamedTuple):
    debt_to_equity_ratio: int
    minimum_customer_rating: CustomerRating


class LoanDecision(BaseModel):
    decision: Literal["approved", "rejected", "referred"]
    reason_code: str
    customer_message: str


_RATING_RANK = {
    "poor": 0,
    "fair": 1,
    "good": 2,
    "great": 3,
    "excellent": 4,
}

_CENT = Decimal("0.01")


def policy_rule_for(loan_type: str, amount_usd: Decimal) -> PolicyRule | None:
    if amount_usd <= 0:
        return None

    if loan_type == "auto":
        return PolicyRule(5, "fair") if amount_usd < 10_000 else PolicyRule(7, "good")
    if loan_type == "recreational_vehicle":
        return PolicyRule(6, "good")
    if loan_type == "home_improvement":
        return (
            PolicyRule(4, "fair")
            if amount_usd < 20_000
            else PolicyRule(6, "fair")
        )
    if loan_type == "personal":
        if amount_usd < 100:
            return PolicyRule(1000, "poor")
        if amount_usd < 500:
            return PolicyRule(500, "fair")
        if amount_usd < 5_000:
            return PolicyRule(200, "good")
        return PolicyRule(100, "great")
    return None


def minimum_required_equity(
    total_debt_usd: Decimal, debt_to_equity_ratio: int
) -> Decimal:
    if total_debt_usd < 0:
        raise ValueError("Total debt cannot be negative.")
    if debt_to_equity_ratio <= 0:
        raise ValueError("Debt-to-equity ratio must be positive.")
    return (total_debt_usd / Decimal(debt_to_equity_ratio)).quantize(
        _CENT, rounding=ROUND_HALF_UP
    )


def determine_loan_decision(
    *,
    request: LoanRequest,
    existing_balance_usd: Decimal,
    extracted_policy: PolicyCriteria,
    customer_profile: CustomerProfile,
    meets_minimum_equity: bool | None,
) -> LoanDecision:
    amount = (
        Decimal(str(request.requested_amount_usd))
        if request.requested_amount_usd is not None
        else Decimal("0")
    )
    expected_rule = policy_rule_for(request.loan_type, amount)
    if request.clarification_needed or expected_rule is None:
        return LoanDecision(
            decision="referred",
            reason_code="missing_or_unsupported_request",
            customer_message=(
                "I couldn't complete the preliminary screening. A loan officer "
                "can help review your request."
            ),
        )

    if (
        not extracted_policy.criteria_found
        or extracted_policy.debt_to_equity_ratio
        != expected_rule.debt_to_equity_ratio
        or extracted_policy.minimum_customer_rating
        != expected_rule.minimum_customer_rating
    ):
        return LoanDecision(
            decision="referred",
            reason_code="policy_criteria_unavailable_or_inconsistent",
            customer_message=(
                "I couldn't complete the preliminary screening. A loan officer "
                "can help review your request."
            ),
        )

    rating = customer_profile.customer_rating
    if rating is None or meets_minimum_equity is None:
        return LoanDecision(
            decision="referred",
            reason_code="required_customer_information_unavailable",
            customer_message=(
                "I couldn't complete the preliminary screening. A loan officer "
                "can help review your request."
            ),
        )

    if existing_balance_usd < 0:
        raise ValueError("Outstanding loan balance cannot be negative.")

    rating_passes = _RATING_RANK[rating] >= _RATING_RANK[
        expected_rule.minimum_customer_rating
    ]
    if not rating_passes or not meets_minimum_equity:
        return LoanDecision(
            decision="rejected",
            reason_code="preliminary_criteria_not_met",
            customer_message=(
                "We're unable to approve this application at this time. Please "
                "contact a loan officer to discuss available options."
            ),
        )

    return LoanDecision(
        decision="approved",
        reason_code="preliminary_criteria_met",
        customer_message=(
            "Your application passed the preliminary screening. A loan officer "
            "will contact you to review next steps. This is not a final loan "
            "decision."
        ),
    )
