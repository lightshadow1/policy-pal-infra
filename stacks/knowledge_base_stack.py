"""KnowledgeBaseStack — S3 docs bucket + S3 Vectors bucket + Bedrock KB.

Replaces the keyword retrieval used by the policy-pal reference repo
with semantic search backed by S3 Vectors.

NOTE: S3 Vectors is GA (December 2025). The L2 ``aws_s3vectors`` module
may not be present in every CDK release yet, so we use ``CfnResource``
to drop directly to the CloudFormation type ``AWS::S3Vectors::VectorBucket``
and ``AWS::S3Vectors::Index``. Swap to L2 when it lands.
"""

from __future__ import annotations

from aws_cdk import (
    CfnOutput,
    CfnResource,
    RemovalPolicy,
    Stack,
)
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from constructs import Construct

from config import settings


class KnowledgeBaseStack(Stack):
    """S3 docs bucket + S3 Vectors index + Bedrock KB + Bedrock data source."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        audit_table_arn: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        account_id = self.account

        # ── 1. S3 bucket for raw policy text files ────────────────────────────
        self.docs_bucket = s3.Bucket(
            self,
            "DocsBucket",
            bucket_name=f"{settings.APP_NAME}-docs-{account_id}",
            versioned=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        # ── 2. S3 Vectors bucket + index (L1 — GA Dec 2025) ──────────────────
        # S3 Vectors replaces OpenSearch Serverless as the KB vector store
        # (~90% cost reduction at moderate query volume).
        # Using CfnResource with the raw CloudFormation type until the
        # aws-cdk L2 ``aws_s3vectors`` module ships.
        vector_bucket_name = f"{settings.APP_NAME}-vectors-{account_id}"
        vector_bucket = CfnResource(
            self,
            "VectorBucket",
            type="AWS::S3Vectors::VectorBucket",
            properties={
                "VectorBucketName": vector_bucket_name,
            },
        )
        vector_bucket.apply_removal_policy(RemovalPolicy.DESTROY)

        vector_index_name = f"{settings.APP_NAME}-index-v2"
        vector_index = CfnResource(
            self,
            "VectorIndex",
            type="AWS::S3Vectors::Index",
            properties={
                "VectorBucketName": vector_bucket_name,
                "IndexName": vector_index_name,
                # Titan v2 embedding dimension is 1024
                "DataType": "float32",
                "Dimension": 1024,
                "DistanceMetric": "cosine",
                # Bedrock KB writes the chunk text into AMAZON_BEDROCK_TEXT.
                # S3 Vectors caps *filterable* metadata at 2048 bytes per record,
                # so we mark this key as non-filterable to keep chunks above
                # that size ingestable. Bedrock KB also expects AMAZON_BEDROCK_*
                # metadata keys to be non-filterable.
                "MetadataConfiguration": {
                    "NonFilterableMetadataKeys": [
                        "AMAZON_BEDROCK_TEXT",
                        "AMAZON_BEDROCK_METADATA",
                    ],
                },
            },
        )
        vector_index.add_dependency(vector_bucket)
        vector_index.apply_removal_policy(RemovalPolicy.DESTROY)

        vector_bucket_arn = (
            f"arn:aws:s3vectors:{settings.REGION}:{account_id}:"
            f"bucket/{vector_bucket_name}"
        )
        vector_index_arn = f"{vector_bucket_arn}/index/{vector_index_name}"

        # ── 3. IAM role used by Bedrock KB ───────────────────────────────────
        # Inline policies live on the role itself rather than as a separate
        # AWS::IAM::Policy resource — Bedrock validates the role's access to
        # the index *during* KB creation, before any post-create attachment
        # would land. Using inline_policies makes the grants part of the
        # role-creation request, not a downstream attachment.
        self.kb_role = iam.Role(
            self,
            "KbRole",
            role_name=f"{settings.APP_NAME}-kb-role",
            assumed_by=iam.ServicePrincipal("bedrock.amazonaws.com"),
            description="Service role assumed by Bedrock Knowledge Base.",
            inline_policies={
                "DocsBucketRead": iam.PolicyDocument(statements=[
                    iam.PolicyStatement(
                        actions=["s3:GetObject", "s3:ListBucket"],
                        resources=[
                            self.docs_bucket.bucket_arn,
                            f"{self.docs_bucket.bucket_arn}/*",
                        ],
                    ),
                ]),
                "EmbeddingModelInvoke": iam.PolicyDocument(statements=[
                    iam.PolicyStatement(
                        actions=["bedrock:InvokeModel"],
                        resources=[settings.EMBEDDING_MODEL_ARN],
                    ),
                ]),
                "S3VectorsAccess": iam.PolicyDocument(statements=[
                    iam.PolicyStatement(
                        actions=[
                            "s3vectors:PutVectors",
                            "s3vectors:GetVectors",
                            "s3vectors:QueryVectors",
                            "s3vectors:DeleteVectors",
                            "s3vectors:ListVectors",
                            "s3vectors:GetIndex",
                        ],
                        resources=[vector_bucket_arn, vector_index_arn],
                    ),
                ]),
            },
        )

        # ── 4. Bedrock Knowledge Base (S3 Vectors backed) ────────────────────
        self.knowledge_base = bedrock.CfnKnowledgeBase(
            self,
            "KnowledgeBase",
            name=settings.KB_NAME,
            description="Policy Pal — internal HR/IT policy documents.",
            role_arn=self.kb_role.role_arn,
            knowledge_base_configuration=(
                bedrock.CfnKnowledgeBase.KnowledgeBaseConfigurationProperty(
                    type="VECTOR",
                    vector_knowledge_base_configuration=(
                        bedrock.CfnKnowledgeBase
                        .VectorKnowledgeBaseConfigurationProperty(
                            embedding_model_arn=settings.EMBEDDING_MODEL_ARN,
                        )
                    ),
                )
            ),
            storage_configuration=(
                bedrock.CfnKnowledgeBase.StorageConfigurationProperty(
                    type="S3_VECTORS",
                    # The L2 storage_configuration union accepts any of several
                    # vendor blocks; ``s3_vectors_configuration`` is the one
                    # that targets AWS::S3Vectors. Property name lives on the
                    # raw CloudFormation type as ``S3VectorsConfiguration``.
                )
            ),
        )
        # Inject the s3_vectors_configuration via raw overrides so that this
        # builds against CDK versions that pre-date the typed property.
        self.knowledge_base.add_property_override(
            "StorageConfiguration.S3VectorsConfiguration.IndexArn",
            vector_index_arn,
        )
        self.knowledge_base.add_dependency(vector_index)

        # ── 5. Data source pointing at the docs bucket ───────────────────────
        self.data_source = bedrock.CfnDataSource(
            self,
            "PoliciesDataSource",
            knowledge_base_id=self.knowledge_base.attr_knowledge_base_id,
            name=f"{settings.APP_NAME}-policies-v2",
            data_source_configuration=(
                bedrock.CfnDataSource.DataSourceConfigurationProperty(
                    type="S3",
                    s3_configuration=bedrock.CfnDataSource.S3DataSourceConfigurationProperty(
                        bucket_arn=self.docs_bucket.bucket_arn,
                    ),
                )
            ),
            vector_ingestion_configuration=(
                bedrock.CfnDataSource.VectorIngestionConfigurationProperty(
                    chunking_configuration=(
                        bedrock.CfnDataSource.ChunkingConfigurationProperty(
                            chunking_strategy="SEMANTIC",
                            semantic_chunking_configuration=(
                                bedrock.CfnDataSource
                                .SemanticChunkingConfigurationProperty(
                                    max_tokens=500,
                                    buffer_size=0,
                                    breakpoint_percentile_threshold=80,
                                )
                            ),
                        )
                    ),
                )
            ),
            data_deletion_policy="DELETE",
        )

        # ── Outputs ───────────────────────────────────────────────────────────
        CfnOutput(
            self, "KnowledgeBaseId",
            value=self.knowledge_base.attr_knowledge_base_id,
            export_name=f"{settings.APP_NAME}-KnowledgeBaseId",
        )
        CfnOutput(
            self, "KnowledgeBaseArn",
            value=self.knowledge_base.attr_knowledge_base_arn,
            export_name=f"{settings.APP_NAME}-KnowledgeBaseArn",
        )
        CfnOutput(
            self, "DataSourceId",
            value=self.data_source.attr_data_source_id,
            export_name=f"{settings.APP_NAME}-DataSourceId",
        )
        CfnOutput(
            self, "DocumentsBucketName",
            value=self.docs_bucket.bucket_name,
            export_name=f"{settings.APP_NAME}-DocumentsBucketName",
        )
        CfnOutput(
            self, "VectorBucketArn",
            value=vector_bucket_arn,
        )
        CfnOutput(
            self, "VectorIndexArn",
            value=vector_index_arn,
        )
