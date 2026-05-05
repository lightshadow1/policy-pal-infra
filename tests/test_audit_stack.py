"""CDK assertion tests for AuditStack — no real AWS calls."""

from __future__ import annotations

import os
import sys

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config import settings  # noqa: E402
from stacks import AuditStack  # noqa: E402


@pytest.fixture(scope="module")
def template() -> Template:
    app = cdk.App()
    stack = AuditStack(
        app, "test-audit",
        env=cdk.Environment(account="123456789012", region="us-east-1"),
    )
    return Template.from_stack(stack)


def test_dynamodb_table_keys(template: Template) -> None:
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": settings.AUDIT_TABLE_NAME,
            "BillingMode": "PAY_PER_REQUEST",
            "KeySchema": [
                {"AttributeName": "request_id", "KeyType": "HASH"},
                {"AttributeName": "timestamp", "KeyType": "RANGE"},
            ],
        },
    )


def test_dynamodb_has_two_gsis(template: Template) -> None:
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "GlobalSecondaryIndexes": Match.array_with([
                Match.object_like({"IndexName": "user-index"}),
                Match.object_like({"IndexName": "source-document-index"}),
            ])
        },
    )


def test_log_group_30_day_retention(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Logs::LogGroup",
        {
            "LogGroupName": settings.LOG_GROUP_NAME,
            "RetentionInDays": 30,
        },
    )


def test_dashboard_created(template: Template) -> None:
    template.resource_count_is("AWS::CloudWatch::Dashboard", 1)


def test_escalation_rate_alarm_threshold(template: Template) -> None:
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": f"{settings.APP_NAME}-escalation-rate-high",
            "Threshold": 30,
            "ComparisonOperator": "GreaterThanThreshold",
        },
    )


def test_daily_cost_alarm_threshold(template: Template) -> None:
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": f"{settings.APP_NAME}-daily-cost-high",
            "Threshold": 5,
        },
    )


def test_monthly_budget(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Budgets::Budget",
        {
            "Budget": Match.object_like({
                "BudgetType": "COST",
                "TimeUnit": "MONTHLY",
                "BudgetLimit": {"Amount": settings.BUDGET_LIMIT_USD, "Unit": "USD"},
            }),
        },
    )


def test_outputs_present(template: Template) -> None:
    outputs = template.find_outputs("*")
    names = set(outputs.keys())
    assert "AuditTableName" in names
    assert "AuditTableArn" in names
    assert "DashboardUrl" in names
