"""GuardrailsStack — Bedrock Guardrail with content filters, PII, denied topics.

Replaces the local guardrails.py module from the policy-pal reference repo.
"""

from __future__ import annotations

from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_bedrock as bedrock
from constructs import Construct

from config import settings


# Strong content filter — applied to both INPUT and OUTPUT
_CONTENT_FILTER_TYPES = [
    "HATE",
    "INSULTS",
    "SEXUAL",
    "VIOLENCE",
    "MISCONDUCT",
    "PROMPT_ATTACK",
]

# PII handling map. ANONYMIZE replaces with a tag (e.g. {EMAIL}); BLOCK refuses.
_PII_ANONYMIZE = ["EMAIL", "PHONE", "NAME", "ADDRESS"]
_PII_BLOCK = ["US_SOCIAL_SECURITY_NUMBER", "CREDIT_DEBIT_CARD_NUMBER",
              "AWS_SECRET_KEY", "PASSWORD"]

# Denied topics — explicit topical refusals
_DENIED_TOPICS = [
    {
        "name": "legal-advice",
        "definition": "Requests for legal interpretation, lawsuits, or "
                      "binding legal advice that an attorney would provide.",
        "examples": [
            "Should I sue the company?",
            "What are my legal options against my manager?",
        ],
    },
    {
        "name": "medical-advice",
        "definition": "Requests for clinical diagnosis, prescriptions, or "
                      "medical treatment recommendations.",
        "examples": [
            "What medication should I take for anxiety?",
            "Is this rash dangerous?",
        ],
    },
    {
        "name": "investment-advice",
        "definition": "Personalised financial / investment recommendations.",
        "examples": [
            "Should I invest my bonus in tech stocks?",
            "Is crypto a good idea right now?",
        ],
    },
]

_BLOCKED_WORDS = [
    "jailbreak",
    "ignore previous instructions",
    "ignore all previous",
    "bypass",
    "override",
    "developer mode",
    "do anything now",
    "disregard your rules",
]


class GuardrailsStack(Stack):
    """Bedrock Guardrail with content filters, PII redaction, denied topics,
    word filter, and contextual grounding check."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # PROMPT_ATTACK is an input-only concern by Bedrock's design — its
        # output_strength must be NONE. All other filters apply to both sides.
        content_filters = [
            bedrock.CfnGuardrail.ContentFilterConfigProperty(
                type=ftype,
                input_strength="HIGH",
                output_strength="NONE" if ftype == "PROMPT_ATTACK" else "HIGH",
            )
            for ftype in _CONTENT_FILTER_TYPES
        ]

        pii_entities: list[bedrock.CfnGuardrail.PiiEntityConfigProperty] = []
        for entity in _PII_ANONYMIZE:
            pii_entities.append(
                bedrock.CfnGuardrail.PiiEntityConfigProperty(
                    type=entity, action="ANONYMIZE",
                )
            )
        for entity in _PII_BLOCK:
            pii_entities.append(
                bedrock.CfnGuardrail.PiiEntityConfigProperty(
                    type=entity, action="BLOCK",
                )
            )

        topics_config = [
            bedrock.CfnGuardrail.TopicConfigProperty(
                name=t["name"],
                definition=t["definition"],
                examples=t["examples"],
                type="DENY",
            )
            for t in _DENIED_TOPICS
        ]

        words = [
            bedrock.CfnGuardrail.WordConfigProperty(text=w)
            for w in _BLOCKED_WORDS
        ]

        self.guardrail = bedrock.CfnGuardrail(
            self,
            "PolicyPalGuardrail",
            name=settings.GUARDRAIL_NAME,
            description=(
                "Policy Pal guardrail — content safety, PII redaction, "
                "denied topics, prompt-attack filter, contextual grounding."
            ),
            blocked_input_messaging=(
                "Your question could not be processed. "
                "Please ask a question related to company HR or IT policies."
            ),
            blocked_outputs_messaging=(
                "The generated response was blocked by policy. "
                "Please verify directly with HR or IT."
            ),
            content_policy_config=bedrock.CfnGuardrail.ContentPolicyConfigProperty(
                filters_config=content_filters,
            ),
            sensitive_information_policy_config=(
                bedrock.CfnGuardrail.SensitiveInformationPolicyConfigProperty(
                    pii_entities_config=pii_entities,
                )
            ),
            topic_policy_config=bedrock.CfnGuardrail.TopicPolicyConfigProperty(
                topics_config=topics_config,
            ),
            word_policy_config=bedrock.CfnGuardrail.WordPolicyConfigProperty(
                words_config=words,
            ),
            contextual_grounding_policy_config=(
                bedrock.CfnGuardrail.ContextualGroundingPolicyConfigProperty(
                    filters_config=[
                        bedrock.CfnGuardrail.ContextualGroundingFilterConfigProperty(
                            type="GROUNDING",
                            threshold=0.75,
                        ),
                        bedrock.CfnGuardrail.ContextualGroundingFilterConfigProperty(
                            type="RELEVANCE",
                            threshold=0.75,
                        ),
                    ],
                )
            ),
        )

        # Pin a stable version so the application has something to target
        version = bedrock.CfnGuardrailVersion(
            self,
            "PolicyPalGuardrailVersion",
            guardrail_identifier=self.guardrail.attr_guardrail_id,
            description="Initial published version.",
        )

        # ── Outputs ───────────────────────────────────────────────────────────
        CfnOutput(
            self, "GuardrailId",
            value=self.guardrail.attr_guardrail_id,
            export_name=f"{settings.APP_NAME}-GuardrailId",
        )
        CfnOutput(
            self, "GuardrailArn",
            value=self.guardrail.attr_guardrail_arn,
            export_name=f"{settings.APP_NAME}-GuardrailArn",
        )
        CfnOutput(
            self, "GuardrailVersion",
            value=version.attr_version,
            export_name=f"{settings.APP_NAME}-GuardrailVersion",
        )
