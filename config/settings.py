"""Shared configuration for every CDK stack in policy-pal-infra.

Values read from environment (with sensible defaults) so the same code
synthesises against any AWS account without edits.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

APP_NAME = "policy-pal"
REGION = os.getenv("CDK_REGION", "us-east-1")
ACCOUNT = os.getenv("CDK_ACCOUNT", "")

BUDGET_LIMIT_USD = int(os.getenv("BUDGET_LIMIT_USD", "50"))
BUDGET_ALERT_EMAIL = os.getenv("BUDGET_ALERT_EMAIL", "")

# Tags applied to every resource via Tags.of(app)
TAGS: dict[str, str] = {
    "Project": "policy-pal",
    "Blog": "data-slug.com",
    "Environment": "demo",
}

# Anthropic Claude Haiku 4.5 on Bedrock — invoked by policy-pal-aws.
# Claude 4.x must be invoked via an inference profile (cross-region routing),
# not the bare model ID. ``us.*`` profile is the right choice for us-east-1.
HAIKU_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

# Titan v2 embeddings — used by Bedrock Knowledge Base for chunk vectorisation
EMBEDDING_MODEL_ARN = (
    "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0"
)

# Resource naming
AUDIT_TABLE_NAME = f"{APP_NAME}-audit-log"
GUARDRAIL_NAME = f"{APP_NAME}-guardrail"
KB_NAME = f"{APP_NAME}-kb-v2"
LOG_GROUP_NAME = f"/{APP_NAME}/queries"
CW_NAMESPACE = APP_NAME
