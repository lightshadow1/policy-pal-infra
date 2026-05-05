"""policy-pal-infra — CDK entry point.

Deploy order:
    1. AuditStack        (DynamoDB, CW dashboard, alarms, budget)
    2. ComprehendStack   (IAM only)
    3. GuardrailsStack   (Bedrock Guardrail)
    4. KnowledgeBaseStack (S3 + S3 Vectors + Bedrock KB; depends on Audit)
"""

from __future__ import annotations

import aws_cdk as cdk

from config import settings
from stacks import (
    AuditStack,
    ComprehendStack,
    GuardrailsStack,
    KnowledgeBaseStack,
)


def main() -> None:
    app = cdk.App()

    env = cdk.Environment(
        account=settings.ACCOUNT or None,
        region=settings.REGION,
    )

    audit = AuditStack(app, f"{settings.APP_NAME}-audit", env=env)
    comprehend = ComprehendStack(app, f"{settings.APP_NAME}-comprehend", env=env)
    guardrails = GuardrailsStack(app, f"{settings.APP_NAME}-guardrails", env=env)
    kb = KnowledgeBaseStack(
        app,
        f"{settings.APP_NAME}-kb",
        env=env,
        audit_table_arn=audit.table.table_arn,
    )

    # KB depends on the audit stack so deployment order is enforced even
    # though the dependency is logical (shared monitoring), not a CFN ref.
    kb.add_dependency(audit)

    # Apply shared tags to every resource synthesised by the app.
    for key, value in settings.TAGS.items():
        cdk.Tags.of(app).add(key, value)

    app.synth()


if __name__ == "__main__":
    main()
