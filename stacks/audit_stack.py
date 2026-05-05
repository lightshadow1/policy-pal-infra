"""AuditStack — DynamoDB table, CloudWatch log group, dashboard, alarms, budget.

Replaces the local CSV audit log used by the policy-pal reference repo.
"""

from __future__ import annotations

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
)
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_logs as logs
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as sns_subs
from constructs import Construct

from config import settings


class AuditStack(Stack):
    """Persistent audit + observability layer.

    Resources
    ---------
    * DynamoDB table ``policy-pal-audit-log`` — one item per query.
    * GSIs on ``user`` and ``source_document`` for compliance queries.
    * CloudWatch log group ``/policy-pal/queries`` (30-day retention).
    * CloudWatch dashboard with queries/hour, latency, cost/day,
      confidence distribution, and escalation rate.
    * Alarms: escalation rate > 30%, daily cost > $5.
    * AWS Budget at ``BUDGET_LIMIT_USD`` with email alerts at 80% / 100%.
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # ── DynamoDB ──────────────────────────────────────────────────────────
        self.table = dynamodb.Table(
            self,
            "AuditTable",
            table_name=settings.AUDIT_TABLE_NAME,
            partition_key=dynamodb.Attribute(
                name="request_id", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="timestamp", type=dynamodb.AttributeType.STRING
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        self.table.add_global_secondary_index(
            index_name="user-index",
            partition_key=dynamodb.Attribute(
                name="user", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="timestamp", type=dynamodb.AttributeType.STRING
            ),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        self.table.add_global_secondary_index(
            index_name="source-document-index",
            partition_key=dynamodb.Attribute(
                name="source_document", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="timestamp", type=dynamodb.AttributeType.STRING
            ),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # ── CloudWatch log group ──────────────────────────────────────────────
        self.log_group = logs.LogGroup(
            self,
            "QueriesLogGroup",
            log_group_name=settings.LOG_GROUP_NAME,
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=RemovalPolicy.DESTROY,
        )

        # ── Custom metrics emitted by policy-pal-aws audit.emit_metric() ─────
        ns = settings.CW_NAMESPACE

        m_latency = cw.Metric(
            namespace=ns, metric_name="latency_ms",
            statistic="Average", period=Duration.minutes(5),
        )
        m_cost = cw.Metric(
            namespace=ns, metric_name="cost_usd",
            statistic="Sum", period=Duration.hours(1),
        )
        m_confidence = cw.Metric(
            namespace=ns, metric_name="confidence",
            statistic="Average", period=Duration.minutes(5),
        )
        m_escalated = cw.Metric(
            namespace=ns, metric_name="escalated",
            statistic="Sum", period=Duration.minutes(5),
        )
        m_queries = cw.Metric(
            namespace=ns, metric_name="latency_ms",
            statistic="SampleCount", period=Duration.hours(1),
        )

        # Escalation rate as a math expression (escalations / queries)
        m_escalation_rate = cw.MathExpression(
            expression="100 * (e / q)",
            using_metrics={
                "e": m_escalated.with_(period=Duration.hours(1)),
                "q": m_queries,
            },
            label="Escalation rate %",
            period=Duration.hours(1),
        )

        # Daily cost as a math expression (sum over 1 day)
        m_daily_cost = cw.MathExpression(
            expression="FILL(c, 0)",
            using_metrics={
                "c": cw.Metric(
                    namespace=ns, metric_name="cost_usd",
                    statistic="Sum", period=Duration.days(1),
                )
            },
            label="Daily cost USD",
            period=Duration.days(1),
        )

        # ── Dashboard ─────────────────────────────────────────────────────────
        dashboard = cw.Dashboard(
            self,
            "PolicyPalDashboard",
            dashboard_name=f"{settings.APP_NAME}-dashboard",
        )
        dashboard.add_widgets(
            cw.GraphWidget(title="Queries / hour", left=[m_queries], width=12),
            cw.GraphWidget(title="Avg latency (ms)", left=[m_latency], width=12),
        )
        dashboard.add_widgets(
            cw.GraphWidget(title="Cost USD / day", left=[m_daily_cost], width=12),
            cw.GraphWidget(
                title="Confidence (1=HIGH, 0=LOW)",
                left=[m_confidence], width=12,
            ),
        )
        dashboard.add_widgets(
            cw.GraphWidget(title="Escalation rate %", left=[m_escalation_rate], width=24),
        )

        # ── Alarms ────────────────────────────────────────────────────────────
        alarm_topic = sns.Topic(
            self, "AlarmTopic",
            topic_name=f"{settings.APP_NAME}-alarms",
        )
        if settings.BUDGET_ALERT_EMAIL:
            alarm_topic.add_subscription(
                sns_subs.EmailSubscription(settings.BUDGET_ALERT_EMAIL)
            )

        escalation_alarm = cw.Alarm(
            self, "EscalationRateAlarm",
            alarm_name=f"{settings.APP_NAME}-escalation-rate-high",
            alarm_description="Escalation rate exceeded 30% over the last hour.",
            metric=m_escalation_rate,
            threshold=30,
            evaluation_periods=1,
            comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
            treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        )
        escalation_alarm.add_alarm_action(cw_actions.SnsAction(alarm_topic))

        cost_alarm = cw.Alarm(
            self, "DailyCostAlarm",
            alarm_name=f"{settings.APP_NAME}-daily-cost-high",
            alarm_description="Daily Bedrock+infra cost exceeded $5.",
            metric=m_daily_cost,
            threshold=5,
            evaluation_periods=1,
            comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
            treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        )
        cost_alarm.add_alarm_action(cw_actions.SnsAction(alarm_topic))

        # ── Monthly Budget ────────────────────────────────────────────────────
        subscribers: list[budgets.CfnBudget.SubscriberProperty] = []
        if settings.BUDGET_ALERT_EMAIL:
            subscribers = [
                budgets.CfnBudget.SubscriberProperty(
                    address=settings.BUDGET_ALERT_EMAIL,
                    subscription_type="EMAIL",
                )
            ]

        notifications: list = []
        if subscribers:
            notifications = [
                budgets.CfnBudget.NotificationWithSubscribersProperty(
                    notification=budgets.CfnBudget.NotificationProperty(
                        comparison_operator="GREATER_THAN",
                        notification_type="ACTUAL",
                        threshold=80,
                        threshold_type="PERCENTAGE",
                    ),
                    subscribers=subscribers,
                ),
                budgets.CfnBudget.NotificationWithSubscribersProperty(
                    notification=budgets.CfnBudget.NotificationProperty(
                        comparison_operator="GREATER_THAN",
                        notification_type="ACTUAL",
                        threshold=100,
                        threshold_type="PERCENTAGE",
                    ),
                    subscribers=subscribers,
                ),
            ]

        budgets.CfnBudget(
            self,
            "MonthlyBudget",
            budget=budgets.CfnBudget.BudgetDataProperty(
                budget_name=f"{settings.APP_NAME}-monthly",
                budget_type="COST",
                time_unit="MONTHLY",
                budget_limit=budgets.CfnBudget.SpendProperty(
                    amount=settings.BUDGET_LIMIT_USD,
                    unit="USD",
                ),
                cost_filters={"TagKeyValue": [f"user:Project$policy-pal"]},
            ),
            notifications_with_subscribers=notifications or None,
        )

        # ── Outputs ───────────────────────────────────────────────────────────
        CfnOutput(
            self, "AuditTableName",
            value=self.table.table_name,
            export_name=f"{settings.APP_NAME}-AuditTableName",
        )
        CfnOutput(
            self, "AuditTableArn",
            value=self.table.table_arn,
            export_name=f"{settings.APP_NAME}-AuditTableArn",
        )
        CfnOutput(
            self, "DashboardUrl",
            value=(
                f"https://{settings.REGION}.console.aws.amazon.com/cloudwatch/"
                f"home?region={settings.REGION}#dashboards:name="
                f"{settings.APP_NAME}-dashboard"
            ),
        )
        CfnOutput(
            self, "LogGroupName",
            value=self.log_group.log_group_name,
        )
