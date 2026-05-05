"""CDK assertion tests for KnowledgeBaseStack — no real AWS calls."""

from __future__ import annotations

import os
import sys

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config import settings  # noqa: E402
from stacks import KnowledgeBaseStack  # noqa: E402


@pytest.fixture(scope="module")
def template() -> Template:
    app = cdk.App()
    stack = KnowledgeBaseStack(
        app, "test-kb",
        env=cdk.Environment(account="123456789012", region="us-east-1"),
    )
    return Template.from_stack(stack)


def test_docs_bucket_versioned_and_encrypted(template: Template) -> None:
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "VersioningConfiguration": {"Status": "Enabled"},
            "BucketEncryption": Match.object_like({
                "ServerSideEncryptionConfiguration": Match.array_with([
                    Match.object_like({
                        "ServerSideEncryptionByDefault": {
                            "SSEAlgorithm": "AES256"
                        }
                    })
                ]),
            }),
            "PublicAccessBlockConfiguration": Match.object_like({
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            }),
        },
    )


def test_vector_bucket_l1_present(template: Template) -> None:
    template.resource_count_is("AWS::S3Vectors::VectorBucket", 1)
    template.resource_count_is("AWS::S3Vectors::Index", 1)


def test_vector_index_titan_dimension(template: Template) -> None:
    template.has_resource_properties(
        "AWS::S3Vectors::Index",
        {
            "Dimension": 1024,
            "DistanceMetric": "cosine",
            "DataType": "float32",
        },
    )


def test_kb_uses_titan_embedding_model(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::KnowledgeBase",
        {
            "Name": settings.KB_NAME,
            "KnowledgeBaseConfiguration": Match.object_like({
                "Type": "VECTOR",
                "VectorKnowledgeBaseConfiguration": Match.object_like({
                    "EmbeddingModelArn": settings.EMBEDDING_MODEL_ARN,
                }),
            }),
        },
    )


def test_kb_uses_s3_vectors_storage(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::KnowledgeBase",
        {
            "StorageConfiguration": Match.object_like({
                "Type": "S3_VECTORS",
            }),
        },
    )


def test_kb_role_trusts_bedrock(template: Template) -> None:
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": f"{settings.APP_NAME}-kb-role",
            "AssumeRolePolicyDocument": Match.object_like({
                "Statement": Match.array_with([
                    Match.object_like({
                        "Principal": {"Service": "bedrock.amazonaws.com"},
                        "Action": "sts:AssumeRole",
                    }),
                ]),
            }),
        },
    )


def test_data_source_uses_semantic_chunking(template: Template) -> None:
    template.has_resource_properties(
        "AWS::Bedrock::DataSource",
        {
            "VectorIngestionConfiguration": Match.object_like({
                "ChunkingConfiguration": Match.object_like({
                    "ChunkingStrategy": "SEMANTIC",
                }),
            }),
        },
    )
