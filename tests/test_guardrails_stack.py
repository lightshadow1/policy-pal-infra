"""CDK assertion tests for GuardrailsStack — no real AWS calls."""

from __future__ import annotations

import os
import sys

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from stacks import GuardrailsStack  # noqa: E402


@pytest.fixture(scope="module")
def template() -> Template:
    app = cdk.App()
    stack = GuardrailsStack(
        app, "test-guardrails",
        env=cdk.Environment(account="123456789012", region="us-east-1"),
    )
    return Template.from_stack(stack)


def test_guardrail_resource_present(template: Template) -> None:
    template.resource_count_is("AWS::Bedrock::Guardrail", 1)


def test_guardrail_version_published(template: Template) -> None:
    template.resource_count_is("AWS::Bedrock::GuardrailVersion", 1)


def test_prompt_attack_filter_input_only(template: Template) -> None:
    """PROMPT_ATTACK is input-only — Bedrock requires output_strength=NONE."""
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "ContentPolicyConfig": Match.object_like({
                "FiltersConfig": Match.array_with([
                    Match.object_like({
                        "Type": "PROMPT_ATTACK",
                        "InputStrength": "HIGH",
                        "OutputStrength": "NONE",
                    }),
                ]),
            }),
        },
    )


def test_other_filters_high_both_sides(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "ContentPolicyConfig": Match.object_like({
                "FiltersConfig": Match.array_with([
                    Match.object_like({
                        "Type": "HATE",
                        "InputStrength": "HIGH",
                        "OutputStrength": "HIGH",
                    }),
                ]),
            }),
        },
    )


def test_pii_anonymize_includes_email(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "SensitiveInformationPolicyConfig": Match.object_like({
                "PiiEntitiesConfig": Match.array_with([
                    Match.object_like({"Type": "EMAIL", "Action": "ANONYMIZE"}),
                ]),
            }),
        },
    )


def test_pii_block_includes_ssn(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "SensitiveInformationPolicyConfig": Match.object_like({
                "PiiEntitiesConfig": Match.array_with([
                    Match.object_like({
                        "Type": "US_SOCIAL_SECURITY_NUMBER",
                        "Action": "BLOCK",
                    }),
                ]),
            }),
        },
    )


def test_denied_topics_present(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "TopicPolicyConfig": Match.object_like({
                "TopicsConfig": Match.array_with([
                    Match.object_like({"Name": "legal-advice", "Type": "DENY"}),
                    Match.object_like({"Name": "medical-advice", "Type": "DENY"}),
                    Match.object_like({"Name": "investment-advice", "Type": "DENY"}),
                ]),
            }),
        },
    )


def test_grounding_threshold_075(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "ContextualGroundingPolicyConfig": Match.object_like({
                "FiltersConfig": Match.array_with([
                    Match.object_like({"Type": "GROUNDING", "Threshold": 0.75}),
                ]),
            }),
        },
    )


def test_word_filter_includes_jailbreak(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::Guardrail",
        {
            "WordPolicyConfig": Match.object_like({
                "WordsConfig": Match.array_with([
                    Match.object_like({"Text": "jailbreak"}),
                ]),
            }),
        },
    )
