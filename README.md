# policy-pal-infra

AWS CDK infrastructure for **Policy Pal** — the production AWS variant of the
[`policy-pal`](https://github.com/lightshadow1/policy-pal) demo featured in
the data-slug.com enterprise LLM blog series. This repo provisions the four
managed-service backends that the
[`policy-pal-aws`](../policy-pal-aws) application talks to.

> ⚠️ **Teardown reminder**
>
> This is a demo project. **Run `cdk destroy --all` when you are done.**
> Bedrock Knowledge Bases, S3 Vectors indexes, and active guardrails accrue
> charges for as long as they exist. Every resource is created with
> `RemovalPolicy.DESTROY` so teardown is one command.

## Architecture

Four CDK stacks. The `policy-pal-aws` application consumes them at
runtime; only `KnowledgeBaseStack` has a CDK dependency on `AuditStack`.

```mermaid
flowchart TB
    Client[["📱 policy-pal-aws<br/>Streamlit / CLI / compare_models"]]

    Client -->|"detect_dominant_language<br/>detect_pii_entities"| Comp
    Client -->|"invoke_model<br/>apply_guardrail"| Guard
    Client -->|"retrieve()"| BKB
    Client -->|"put_item / Query"| DDB
    Client -->|"put_metric_data"| Dash

    subgraph AuditStack ["🗂️ AuditStack"]
        DDB[("DynamoDB<br/>policy-pal-audit-log<br/>+ user-index GSI<br/>+ source-document-index GSI")]
        LogGrp["CW Log Group<br/>/policy-pal/queries (30d)"]
        Dash["CW Dashboard<br/>+ Alarms (escalation, cost)"]
        Budget["AWS Budget $50/mo"]
        Topic((SNS<br/>policy-pal-alarms))
        Dash --> Topic
        Budget --> Topic
        Topic -->|email| Email((📧))
    end

    subgraph ComprehendStack ["🪪 ComprehendStack — IAM only"]
        AppRole["IAM Role<br/>policy-pal-app-role"]
        Comp["Managed Policy<br/>Comprehend perms"]
        AppRole --- Comp
    end

    subgraph GuardrailsStack ["🛡️ GuardrailsStack"]
        Guard["Bedrock Guardrail (v1)<br/>content · topic · PII<br/>word · contextual grounding"]
    end

    subgraph KnowledgeBaseStack ["📚 KnowledgeBaseStack"]
        BKB["Bedrock Knowledge Base<br/>SEMANTIC chunking, 500 tok"]
        BDS["Bedrock Data Source"]
        KbRole["KB IAM Role<br/>(inline policies)"]
        SDocs[("S3 docs bucket<br/>policy-pal-docs-{acct}")]
        SVec[("S3 Vectors bucket<br/>+ index, Titan v2 dim 1024")]
        BKB --> KbRole
        BKB --> SVec
        BDS --> SDocs
        BDS -->|ingest| BKB
        KbRole -.read.-> SDocs
        KbRole -.read/write.-> SVec
    end

    Client -.assumes.-> AppRole
    KnowledgeBaseStack -.->|"CDK<br/>depends on"| AuditStack
```

## Stacks

| Stack | Purpose | Resources |
|---|---|---|
| `policy-pal-audit` | Audit log + observability | DynamoDB table, GSIs, CW log group, dashboard, alarms, monthly Budget |
| `policy-pal-comprehend` | IAM only | Managed policy for Comprehend, application IAM role |
| `policy-pal-guardrails` | Bedrock Guardrail | Content filters, PII config, denied topics, word filter, grounding 0.75 |
| `policy-pal-kb` | Knowledge Base | S3 docs bucket, S3 Vectors bucket + index (L1), Bedrock KB, data source |

> **S3 Vectors note.** S3 Vectors went GA in December 2025. The L2
> `aws_s3vectors` construct may not be present in every CDK release yet;
> `KnowledgeBaseStack` uses `CfnResource` with the raw CloudFormation type
> `AWS::S3Vectors::VectorBucket` / `AWS::S3Vectors::Index`. Switch to the
> typed L2 once it lands. S3 Vectors replaces OpenSearch Serverless as the
> KB vector store — roughly **90% cheaper** at moderate query volume.

## Prerequisites

- AWS CLI configured (SSO, IAM user, etc.) with permissions to deploy CDK
- Python 3.11+
- [`uv`](https://github.com/astral-sh/uv) for environment management
- Node.js 18+ (only required for the `cdk` CLI binary)
- Bedrock model access for `amazon.titan-embed-text-v2` and
  `anthropic.claude-haiku-4-5-20251001` enabled in your account/region

## Setup

```bash
# 1. Install dependencies
uv sync

# 2. Configure environment
cp .env.example .env
# Edit .env — set CDK_ACCOUNT, CDK_REGION, BUDGET_ALERT_EMAIL

# 3. Bootstrap (first time only, per account/region)
uv run cdk bootstrap

# 4. Synth to verify everything compiles
uv run cdk synth

# 5. Deploy in order (CDK resolves the dependency, but explicit is clearer)
uv run cdk deploy policy-pal-audit
uv run cdk deploy policy-pal-comprehend
uv run cdk deploy policy-pal-guardrails
uv run cdk deploy policy-pal-kb \
    --outputs-file cdk.out/outputs.json

# 6. Upload policies and trigger KB ingestion
uv run python scripts/upload_policies.py
```

## Deploy order

The dependency graph is enforced by `kb.add_dependency(audit)` in `app.py`,
but the recommended manual order is:

1. **AuditStack** — backbone observability (other stacks reference its log group)
2. **ComprehendStack** — IAM only, no runtime cost, deploy whenever
3. **GuardrailsStack** — Bedrock guardrail (build before the KB so the
   application can apply it on day one)
4. **KnowledgeBaseStack** — last because it ingests once the bucket and
   guardrail exist

## Mapping outputs to `policy-pal-aws/.env`

After `cdk deploy --outputs-file cdk.out/outputs.json` the file
`cdk.out/outputs.json` looks like:

```json
{
  "policy-pal-audit":      { "AuditTableName": "policy-pal-audit-log", ... },
  "policy-pal-guardrails": { "GuardrailId": "abc1234567",
                             "GuardrailVersion": "1", ... },
  "policy-pal-kb":         { "KnowledgeBaseId": "ABCD1234EF", ... }
}
```

| `policy-pal-aws/.env` variable | CDK output |
|---|---|
| `BEDROCK_KB_ID` | `policy-pal-kb.KnowledgeBaseId` |
| `BEDROCK_GUARDRAIL_ID` | `policy-pal-guardrails.GuardrailId` |
| `BEDROCK_GUARDRAIL_VERSION` | `policy-pal-guardrails.GuardrailVersion` |
| `DYNAMODB_AUDIT_TABLE` | `policy-pal-audit.AuditTableName` |
| `AWS_REGION` | from `.env` `CDK_REGION` |
| `CLOUDWATCH_NAMESPACE` | hardcoded `policy-pal` |

## Cost estimate

Sized for ~200 internal employees at ~10 queries/employee/month
(2,000 queries/month):

| Service | Estimate |
|---|---|
| Bedrock Claude Haiku 4.5 (input + output) | $4–6 |
| Bedrock Titan v2 embeddings (ingest + query) | $1 |
| Bedrock Knowledge Base orchestration | $5 |
| S3 Vectors (storage + queries) | $1–2 |
| DynamoDB on-demand | <$1 |
| CloudWatch (logs, metrics, dashboard, alarms) | $3–5 |
| Comprehend PII (per 100 chars) | $5–8 |
| **Total** | **~$24–29 / month** |

The compare-equivalent self-hosted OpenSearch Serverless approach starts at
~$345/month for the collection alone, which is why this stack uses S3 Vectors.

## Tests

```bash
uv run pytest -v
```

Tests use `aws_cdk.assertions.Template` only — no real AWS calls, no
network access, no credentials required. They verify the synthesised
CloudFormation template against the spec for each stack:

- `test_audit_stack` — DynamoDB key schema, GSIs, billing mode, alarm thresholds
- `test_guardrails_stack` — PII config, denied topics, content filters, grounding 0.75
- `test_knowledge_base_stack` — bucket versioning, KB embedding model, IAM trust

## Teardown

```bash
uv run cdk destroy --all
```

Every stack uses `RemovalPolicy.DESTROY`. Buckets are configured with
`auto_delete_objects=True`, so destroy is non-interactive.

---

> **AI Disclaimer:** A significant portion of this codebase was generated
> with AI assistance (Anthropic Claude). The code has been reviewed and
> tested, but users should validate behaviour for their specific AWS
> environments and compliance requirements.
