import boto3
import os
import time

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


def handler(event, context):
    now = int(time.time())
    # Scan is acceptable for a small hackathon demo. Production should use a GSI on status/expiry.
    response = TABLE.scan(FilterExpression="#status = :claimed AND expiresAt < :now", ExpressionAttributeNames={"#status": "status"}, ExpressionAttributeValues={":claimed": "claimed", ":now": now})
    released = 0
    for claim in response.get("Items", []):
        claim_key = {"PK": claim["PK"], "SK": claim["SK"]}
        stock_key = {"PK": claim["PK"], "SK": f"STOCK#{claim['stockId']}"}
        try:
            TABLE.meta.client.transact_write_items(TransactItems=[
                {"Update": {"TableName": TABLE.name, "Key": stock_key, "ConditionExpression": "#status = :claimed", "UpdateExpression": "SET #status = :available", "ExpressionAttributeNames": {"#status": "status"}, "ExpressionAttributeValues": {":claimed": "claimed", ":available": "available"}}},
                {"Update": {"TableName": TABLE.name, "Key": claim_key, "ConditionExpression": "#status = :claimed", "UpdateExpression": "SET #status = :expired", "ExpressionAttributeNames": {"#status": "status"}, "ExpressionAttributeValues": {":claimed": "claimed", ":expired": "expired"}}}
            ])
            released += 1
        except Exception:
            pass
    return {"released": released}
