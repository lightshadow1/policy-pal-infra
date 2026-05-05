"""ComprehendStack — IAM-only stack that grants the application role
permission to call Amazon Comprehend.

No infrastructure: the Comprehend service itself is on-demand and has no
deployable resources. This stack publishes the IAM role/policy that
policy-pal-aws assumes when it calls ``comprehend.detect_pii_entities``.
"""

from __future__ import annotations

from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_iam as iam
from constructs import Construct

from config import settings


class ComprehendStack(Stack):
    """IAM role + managed policy for Comprehend usage."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        comprehend_policy = iam.ManagedPolicy(
            self,
            "ComprehendPolicy",
            managed_policy_name=f"{settings.APP_NAME}-comprehend-policy",
            description="Permissions Policy Pal needs to invoke Amazon Comprehend.",
            statements=[
                iam.PolicyStatement(
                    actions=[
                        "comprehend:DetectPiiEntities",
                        "comprehend:DetectEntities",
                        "comprehend:ClassifyDocument",
                    ],
                    resources=["*"],
                )
            ],
        )

        # Application role — assumed by ECS / Lambda / EC2 / local SSO when
        # running policy-pal-aws. Trust policy is open to AWS account
        # principals so the user can attach it to whatever runtime they pick.
        self.app_role = iam.Role(
            self,
            "AppRole",
            role_name=f"{settings.APP_NAME}-app-role",
            assumed_by=iam.CompositePrincipal(
                iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
                iam.ServicePrincipal("lambda.amazonaws.com"),
                iam.ServicePrincipal("ec2.amazonaws.com"),
            ),
            managed_policies=[comprehend_policy],
            description="Runtime role for the policy-pal-aws application.",
        )

        # Inline permissions for Bedrock + DynamoDB + CloudWatch — keeps the
        # application role self-sufficient without depending on the other
        # stack outputs at synth time. Resource scoping is by name.
        self.app_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock:InvokeModel",
                    "bedrock:Retrieve",
                    "bedrock:RetrieveAndGenerate",
                    "bedrock:ApplyGuardrail",
                ],
                resources=["*"],
            )
        )
        self.app_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "dynamodb:PutItem",
                    "dynamodb:GetItem",
                    "dynamodb:Query",
                    "dynamodb:Scan",
                ],
                resources=[
                    f"arn:aws:dynamodb:{settings.REGION}:{self.account}:"
                    f"table/{settings.AUDIT_TABLE_NAME}",
                    f"arn:aws:dynamodb:{settings.REGION}:{self.account}:"
                    f"table/{settings.AUDIT_TABLE_NAME}/index/*",
                ],
            )
        )
        self.app_role.add_to_policy(
            iam.PolicyStatement(
                actions=["cloudwatch:PutMetricData"],
                resources=["*"],
                conditions={
                    "StringEquals": {
                        "cloudwatch:namespace": settings.CW_NAMESPACE,
                    }
                },
            )
        )

        CfnOutput(
            self, "ComprehendPolicyArn",
            value=comprehend_policy.managed_policy_arn,
        )
        CfnOutput(
            self, "AppRoleArn",
            value=self.app_role.role_arn,
            export_name=f"{settings.APP_NAME}-AppRoleArn",
        )
        CfnOutput(
            self, "AppRoleName",
            value=self.app_role.role_name,
            export_name=f"{settings.APP_NAME}-AppRoleName",
        )
