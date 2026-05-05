"""Upload policy .txt files to the S3 docs bucket and trigger a Bedrock
Knowledge Base ingestion job.

Reads CDK outputs from ``cdk.out/outputs.json`` (produced by ``cdk deploy
--outputs-file cdk.out/outputs.json``) so it stays in sync with whatever
the latest synth named the resources.

Usage:
    uv run python scripts/upload_policies.py
    uv run python scripts/upload_policies.py --source ../policy-pal/policies
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import boto3

DEFAULT_SOURCE = Path("../policy-pal-aws/policies/")
DEFAULT_OUTPUTS = Path("cdk.out/outputs.json")
KB_STACK_KEY = "policy-pal-kb"
DOCS_BUCKET_OUTPUT = "DocumentsBucketName"
KB_ID_OUTPUT = "KnowledgeBaseId"
DS_ID_OUTPUT = "DataSourceId"


def load_outputs(path: Path) -> dict:
    if not path.exists():
        sys.exit(
            f"Outputs file not found at {path}. "
            "Run `cdk deploy --outputs-file cdk.out/outputs.json` first."
        )
    return json.loads(path.read_text())


def upload_directory(s3, bucket: str, source: Path) -> int:
    if not source.exists():
        sys.exit(f"Source directory not found: {source}")
    txt_files = sorted(source.glob("*.txt"))
    if not txt_files:
        sys.exit(f"No .txt files found in {source}")
    for path in txt_files:
        key = path.name
        print(f"  uploading {path.name} → s3://{bucket}/{key}")
        s3.upload_file(str(path), bucket, key)
    return len(txt_files)


def start_ingestion_and_wait(
    bedrock_agent,
    kb_id: str,
    ds_id: str,
    poll_interval: int = 10,
) -> str:
    response = bedrock_agent.start_ingestion_job(
        knowledgeBaseId=kb_id,
        dataSourceId=ds_id,
    )
    job_id = response["ingestionJob"]["ingestionJobId"]
    print(f"  ingestion job started: {job_id}")

    while True:
        job = bedrock_agent.get_ingestion_job(
            knowledgeBaseId=kb_id,
            dataSourceId=ds_id,
            ingestionJobId=job_id,
        )["ingestionJob"]
        status = job["status"]
        print(f"  status: {status}")
        if status in ("COMPLETE", "FAILED", "STOPPED"):
            return status
        time.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE,
                        help="Directory of .txt policy files to upload.")
    parser.add_argument("--outputs", type=Path, default=DEFAULT_OUTPUTS,
                        help="Path to cdk outputs JSON.")
    args = parser.parse_args()

    outputs = load_outputs(args.outputs)
    kb_outputs = outputs.get(KB_STACK_KEY)
    if not kb_outputs:
        sys.exit(f"No outputs for stack {KB_STACK_KEY!r} in {args.outputs}.")

    bucket = kb_outputs[DOCS_BUCKET_OUTPUT]
    kb_id = kb_outputs[KB_ID_OUTPUT]
    ds_id = kb_outputs[DS_ID_OUTPUT]

    print(f"Uploading policies from {args.source} → s3://{bucket}/")
    s3 = boto3.client("s3")
    n = upload_directory(s3, bucket, args.source)
    print(f"Uploaded {n} file(s).")

    print(f"\nTriggering Bedrock KB sync (knowledgeBase={kb_id}, dataSource={ds_id})")
    bedrock_agent = boto3.client("bedrock-agent")
    final = start_ingestion_and_wait(bedrock_agent, kb_id, ds_id)

    if final == "COMPLETE":
        print("\nIngestion complete. KB is ready to serve queries.")
    else:
        sys.exit(f"\nIngestion ended with status {final}. Check the Bedrock console.")


if __name__ == "__main__":
    main()
