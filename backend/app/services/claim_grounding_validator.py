"""Deterministic & Semantic Claim-Grounding Validator (Anti-Fabrication Gate)."""

import re
from dataclasses import dataclass, field
from typing import Any

from app.ai.schemas import TailoredResumeDraft

_STOPWORDS = {
    "with",
    "that",
    "this",
    "from",
    "into",
    "using",
    "built",
    "developed",
    "designed",
    "managed",
    "created",
    "implemented",
    "worked",
    "across",
    "through",
}


@dataclass(frozen=True)
class GroundingValidationResult:
    """Result of verifying generated resume claims against verified user evidence."""

    is_valid: bool
    grounded_claim_count: int = 0
    total_claim_count: int = 0
    ungrounded_claims: list[str] = field(default_factory=list)
    invalid_fact_ids: list[str] = field(default_factory=list)
    claim_to_source_map: list[dict[str, Any]] = field(default_factory=list)


def _extract_numbers(text: str) -> set[str]:
    return set(re.findall(r"\b\d+(?:\.\d+)?%?\b", text))


def _extract_keywords(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.-]{2,}", text.lower())
    return {w for w in words if w not in _STOPWORDS}


def validate_claim_grounding(
    draft: TailoredResumeDraft,
    verified_fact_ids: set[str],
    retrieved_chunk_ids: set[str] | None = None,
    evidence_text_map: dict[str, str] | None = None,
) -> GroundingValidationResult:
    """Verify both ID existence AND that cited evidence text actually supports the claim."""
    allowed_ids = set(verified_fact_ids)
    if retrieved_chunk_ids:
        allowed_ids.update(retrieved_chunk_ids)

    ungrounded: list[str] = []
    invalid_ids: list[str] = []
    source_map: list[dict[str, Any]] = []
    grounded_count = 0

    all_claims = [*draft.experience_bullets, *draft.project_bullets]
    for claim in all_claims:
        if not claim.evidence_fact_ids:
            ungrounded.append(claim.claim_text)
            source_map.append(
                {
                    "claim": claim.claim_text,
                    "source_section": claim.source_section,
                    "evidence_ids": [],
                    "grounded": False,
                    "reason": "missing_evidence_id",
                }
            )
            continue

        missing = [fid for fid in claim.evidence_fact_ids if fid not in allowed_ids]
        if missing:
            ungrounded.append(claim.claim_text)
            invalid_ids.extend(missing)
            source_map.append(
                {
                    "claim": claim.claim_text,
                    "source_section": claim.source_section,
                    "evidence_ids": claim.evidence_fact_ids,
                    "grounded": False,
                    "reason": "invalid_evidence_id",
                }
            )
            continue

        # Semantic/lexical support check when evidence text is available
        if evidence_text_map is not None:
            combined_evidence = " ".join(
                evidence_text_map.get(fid, "") for fid in claim.evidence_fact_ids
            )
            if combined_evidence.strip():
                claim_nums = _extract_numbers(claim.claim_text)
                ev_nums = _extract_numbers(combined_evidence)
                if not claim_nums.issubset(ev_nums):
                    ungrounded.append(claim.claim_text)
                    source_map.append(
                        {
                            "claim": claim.claim_text,
                            "source_section": claim.source_section,
                            "evidence_ids": claim.evidence_fact_ids,
                            "grounded": False,
                            "reason": "unsupported_metric_in_claim",
                        }
                    )
                    continue

                claim_kw = _extract_keywords(claim.claim_text)
                ev_kw = _extract_keywords(combined_evidence)
                if claim_kw and len(claim_kw & ev_kw) == 0:
                    ungrounded.append(claim.claim_text)
                    source_map.append(
                        {
                            "claim": claim.claim_text,
                            "source_section": claim.source_section,
                            "evidence_ids": claim.evidence_fact_ids,
                            "grounded": False,
                            "reason": "cited_evidence_does_not_support_claim",
                        }
                    )
                    continue

        grounded_count += 1
        source_map.append(
            {
                "claim": claim.claim_text,
                "source_section": claim.source_section,
                "evidence_ids": claim.evidence_fact_ids,
                "grounded": True,
            }
        )

    return GroundingValidationResult(
        is_valid=len(ungrounded) == 0 and len(invalid_ids) == 0,
        grounded_claim_count=grounded_count,
        total_claim_count=len(all_claims),
        ungrounded_claims=ungrounded,
        invalid_fact_ids=sorted(set(invalid_ids)),
        claim_to_source_map=source_map,
    )
