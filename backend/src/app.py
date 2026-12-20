import boto3
import json
import time
import uuid
import os
import re
from decimal import Decimal
from botocore.exceptions import ClientError

TABLE = boto3.resource("dynamodb").Table(__import__("os").environ["TABLE_NAME"])
LOCATION = boto3.client("location")
BEDROCK = boto3.client("bedrock-runtime")
from botocore.config import Config
S3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "ap-south-1"), config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
PROOF_BUCKET = os.environ["PROOF_BUCKET"]


def json_response(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"}, "body": json.dumps(body, default=lambda value: float(value) if isinstance(value, Decimal) else str(value))}


def parse_groups(raw):
    # API Gateway sends array claims as a string like "[Volunteer Coordinator]"
    if isinstance(raw, (list, tuple, set)):
        return [str(group) for group in raw]
    text = str(raw or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [group for group in re.split(r"[,\s]+", text) if group]


def jwt_claims(event):
    claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
    return claims, parse_groups(claims.get("cognito:groups", ""))


def org_and_subject(event):
    claims, groups = jwt_claims(event)
    return claims.get("custom:orgId") or "org-hub", claims.get("sub"), groups


def can_match(stock, need):
    return stock.get("status") == "available" and need.get("status") == "open" and stock.get("itemType", "").lower() == need.get("itemType", "").lower() and (stock.get("condition") == "Good" or need.get("recipientType") == "Animal shelter")


def org_items(org, prefix):
    items = []
    response = TABLE.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}")
        & boto3.dynamodb.conditions.Key("SK").begins_with(prefix)
    )
    items.extend(response.get("Items", []))
    while response.get("LastEvaluatedKey"):
        response = TABLE.query(
            KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}")
            & boto3.dynamodb.conditions.Key("SK").begins_with(prefix),
            ExclusiveStartKey=response["LastEvaluatedKey"],
        )
        items.extend(response.get("Items", []))
    return items


def create_need_alerts(org, need, previous_qty, previous_status):
    reduced = need.get("qty", 0) < previous_qty
    closed = previous_status == "open" and need.get("status") != "open"
    if not reduced and not closed:
        return 0
    message_en = (
        f"The need at {need.get('site', 'your shelter')} was closed while you were en route. Contact the coordinator before continuing."
        if closed else
        f"The need at {need.get('site', 'your shelter')} was reduced to {need.get('qty', 0)} items while you were en route. Please check with the coordinator."
    )
    message_hi = (
        f"आपके रास्ते में रहते हुए {need.get('site', 'आपके आश्रय')} की ज़रूरत बंद कर दी गई है। आगे बढ़ने से पहले समन्वयक से संपर्क करें।"
        if closed else
        f"आपके रास्ते में रहते हुए {need.get('site', 'आपके आश्रय')} की ज़रूरत घटाकर {need.get('qty', 0)} सामान कर दी गई है। कृपया समन्वयक से संपर्क करें।"
    )
    active = [claim for claim in org_items(org, "CLAIM#")
              if claim.get("needId") == need.get("id") and claim.get("status") in ("claimed", "picked_up")]
    now = int(time.time())
    for claim in active:
        alert_id = str(uuid.uuid4())
        TABLE.put_item(Item={
            "PK": f"ORG#{org}", "SK": f"ALERT#{alert_id}", "id": alert_id,
            "type": "need_closed" if closed else "need_reduced",
            "targetUser": claim.get("volunteerId"), "needId": need.get("id"),
            "claimId": claim.get("id"), "messageEn": message_en, "messageHi": message_hi,
            "createdAt": now, "ttl": now + 7 * 86400,
        })
    return len(active)


def handler(event, context):
    method = event["requestContext"]["http"]["method"]
    path = event["rawPath"]
    _, _, groups = org_and_subject(event)
    if not ({"Donor", "CollectionStaff", "Volunteer", "Coordinator"} & set(groups)):
        return json_response(403, {"error": "An assigned Blanket Run group is required"})
    if method == "GET" and path == "/stock":
        org, _, _ = org_and_subject(event)
        rows = TABLE.query(KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}") & boto3.dynamodb.conditions.Key("SK").begins_with("STOCK#"))["Items"]
        return json_response(200, rows)
    if method == "POST" and path == "/stock":
        if not ({"Donor", "CollectionStaff", "Coordinator"} & set(groups)):
            return json_response(403, {"error": "Donor, collection staff, or coordinator role required"})
        org, subject, _ = org_and_subject(event)
        body = json.loads(event.get("body") or "{}")
        item_id = str(uuid.uuid4())
        item = {"PK": f"ORG#{org}", "SK": f"STOCK#{item_id}", "GSI1PK": "STOCK", "GSI1SK": f"available#{item_id}", "id": item_id, "orgId": org, "status": "available", "createdBy": subject, "itemType": body["itemType"], "qty": int(body["qty"]), "condition": body["condition"], "site": body["site"], "address": body.get("address", ""), "lat": Decimal(str(body.get("lat", 28.6139))), "lng": Decimal(str(body.get("lng", 77.2090)))}
        TABLE.put_item(Item=item)
        return json_response(201, item)
    if method == "GET" and path == "/needs":
        org, _, _ = org_and_subject(event)
        rows = TABLE.query(KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}") & boto3.dynamodb.conditions.Key("SK").begins_with("NEED#"))["Items"]
        return json_response(200, rows)
    if method == "POST" and path == "/needs":
        if "Coordinator" not in groups:
            return json_response(403, {"error": "Coordinator role required"})
        org, subject, _ = org_and_subject(event)
        body = json.loads(event.get("body") or "{}")
        item_id = body.get("id") or str(uuid.uuid4())
        item = {"PK": f"ORG#{org}", "SK": f"NEED#{item_id}", "GSI1PK": "NEED", "GSI1SK": f"open#{item_id}", "id": item_id, "orgId": org, "status": "open", "createdBy": subject, "createdAt": int(time.time()), "itemType": body["itemType"], "qty": int(body["qty"]), "recipientType": body["recipientType"], "deadline": body.get("deadline", ""), "urgency": int(body.get("urgency", 50)), "site": body["site"], "address": body.get("address", ""), "lat": Decimal(str(body.get("lat", 28.6139))), "lng": Decimal(str(body.get("lng", 77.2090)))}
        TABLE.put_item(Item=item)
        return json_response(201, item)
    if method == "GET" and path == "/matches":
        org, _, _ = org_and_subject(event)
        stocks = TABLE.query(KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}") & boto3.dynamodb.conditions.Key("SK").begins_with("STOCK#"))["Items"]
        needs = TABLE.query(KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}") & boto3.dynamodb.conditions.Key("SK").begins_with("NEED#"))["Items"]
        matches = [{"stock": stock, "need": need} for stock in stocks for need in needs if can_match(stock, need)]
        return json_response(200, matches)
    if method == "POST" and path == "/claims":
        if "Volunteer" not in groups:
            return json_response(403, {"error": "Volunteer role required"})
        org, subject, identity_claims = org_and_subject(event)
        body = json.loads(event.get("body") or "{}")
        stock_id, need_id = body["stockId"], body["needId"]
        stock_key = {"PK": f"ORG#{org}", "SK": f"STOCK#{stock_id}"}
        stock = TABLE.get_item(Key=stock_key).get("Item")
        if not stock:
            return json_response(404, {"error": "Stock not found"})
        need = TABLE.get_item(Key={"PK": f"ORG#{org}", "SK": f"NEED#{need_id}"}).get("Item")
        if not stock or not need or not can_match(stock, need):
            return json_response(409, {"error": "just claimed", "code": "JUST_CLAIMED"})
        qty = min(int(stock["qty"]), int(need["qty"]))
        now = int(time.time())
        expires = now + 20 * 60
        claim_id = str(uuid.uuid4())
        claim = {"PK": f"ORG#{org}", "SK": f"CLAIM#{claim_id}", "GSI1PK": "CLAIM", "GSI1SK": f"claimed#{expires}#{claim_id}", "id": claim_id, "stockId": stock_id, "needId": need_id, "volunteerId": subject, "status": "claimed", "qty": qty, "createdAt": now, "claimedAt": now, "expiresAt": expires, "ttl": expires + 86400}
        if need.get("createdAt") is not None:
            claim["claimAgeSeconds"] = max(0, now - int(need["createdAt"]))
        try:
            TABLE.meta.client.transact_write_items(TransactItems=[
                {"Update": {"TableName": TABLE.name, "Key": stock_key, "ConditionExpression": "attribute_exists(PK) AND #status = :available", "UpdateExpression": "SET #status = :claimed", "ExpressionAttributeNames": {"#status": "status"}, "ExpressionAttributeValues": {":available": "available", ":claimed": "claimed"}}},
                {"Put": {"TableName": TABLE.name, "Item": {k: (Decimal(str(v)) if isinstance(v, float) else v) for k, v in claim.items()}, "ConditionExpression": "attribute_not_exists(PK)"}}
            ])
        except ClientError as error:
            if error.response["Error"]["Code"] in ("TransactionCanceledException", "ConditionalCheckFailedException"):
                return json_response(409, {"error": "just claimed", "code": "JUST_CLAIMED"})
            raise
        return json_response(201, claim)
    if method == "GET" and path == "/claims":
        org, subject, groups = org_and_subject(event)
        rows = TABLE.query(KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}") & boto3.dynamodb.conditions.Key("SK").begins_with("CLAIM#"))["Items"]
        if "Volunteer" in groups:
            rows = [row for row in rows if row.get("volunteerId") == subject]
        return json_response(200, rows)
    if method == "POST" and path.startswith("/claims/") and path.endswith("/proof"):
        if "Volunteer" not in groups:
            return json_response(403, {"error": "Volunteer role required"})
        claim_id = path.split("/")[2]
        org, subject, _ = org_and_subject(event)
        claim = TABLE.get_item(Key={"PK": f"ORG#{org}", "SK": f"CLAIM#{claim_id}"}).get("Item")
        if not claim:
            return json_response(404, {"error": "Claim not found"})
        if claim.get("volunteerId") != subject:
            return json_response(403, {"error": "This claim belongs to another volunteer"})
        if claim.get("status") != "picked_up":
            return json_response(409, {"error": "Confirm pickup before adding delivery proof"})
        body = json.loads(event.get("body") or "{}")
        content_type = body.get("contentType", "")
        extensions = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
        if content_type not in extensions:
            return json_response(400, {"error": "Choose a JPG, PNG, or WebP photo"})
        key = f"proof/{org}/{claim_id}/{uuid.uuid4()}.{extensions[content_type]}"
        url = S3.generate_presigned_url(
            "put_object",
            Params={"Bucket": PROOF_BUCKET, "Key": key, "ContentType": content_type},
            ExpiresIn=300,
        )
        return json_response(200, {"uploadUrl": url, "proofKey": key})
    if method == "GET" and path.startswith("/claims/") and path.endswith("/proof"):
        claim_id = path.split("/")[2]
        org, subject, groups = org_and_subject(event)
        claim = TABLE.get_item(Key={"PK": f"ORG#{org}", "SK": f"CLAIM#{claim_id}"}).get("Item")
        if not claim:
            return json_response(404, {"error": "Claim not found"})
        if claim.get("volunteerId") != subject and "Coordinator" not in groups:
            return json_response(403, {"error": "You cannot view this proof"})
        if not claim.get("proofKey"):
            return json_response(404, {"error": "No proof photo is attached"})
        url = S3.generate_presigned_url(
            "get_object", Params={"Bucket": PROOF_BUCKET, "Key": claim["proofKey"]}, ExpiresIn=300,
        )
        return json_response(200, {"url": url})
    if method == "PATCH" and path.startswith("/claims/"):
        claim_id = path.rsplit("/", 1)[-1]
        org, subject, groups = org_and_subject(event)
        claim_key = {"PK": f"ORG#{org}", "SK": f"CLAIM#{claim_id}"}
        claim = TABLE.get_item(Key=claim_key).get("Item")
        if not claim:
            return json_response(404, {"error": "Claim not found"})
        if claim.get("volunteerId") != subject:
            return json_response(403, {"error": "This claim belongs to another volunteer"})
        body = json.loads(event.get("body") or "{}")
        status = body.get("status")
        if status not in ("picked_up", "delivered"):
            return json_response(400, {"error": "Invalid status"})
        expected_status = "claimed" if status == "picked_up" else "picked_up"
        if claim.get("status") != expected_status:
            return json_response(409, {"error": "Claim status changed; refresh deliveries and try again"})
        proof_key = body.get("proofKey")
        if status == "delivered":
            expected_prefix = f"proof/{org}/{claim_id}/"
            if not proof_key or not proof_key.startswith(expected_prefix):
                return json_response(400, {"error": "Upload a delivery photo before marking it delivered"})
            try:
                uploaded = S3.head_object(Bucket=PROOF_BUCKET, Key=proof_key)
            except Exception:
                return json_response(400, {"error": "Delivery photo upload was not found; try again"})
            if uploaded.get("ContentLength", 0) > 8 * 1024 * 1024:
                S3.delete_object(Bucket=PROOF_BUCKET, Key=proof_key)
                return json_response(400, {"error": "Choose a photo smaller than 8 MB"})
            claim["proofKey"] = proof_key
            claim["deliveredAt"] = int(time.time())
        claim["status"] = status
        TABLE.put_item(Item=claim)
        stock_key = {"PK": f"ORG#{org}", "SK": f"STOCK#{claim['stockId']}"}
        TABLE.update_item(Key=stock_key, UpdateExpression="SET #status = :status", ExpressionAttributeNames={"#status": "status"}, ExpressionAttributeValues={":status": status})
        if status == "delivered":
            need_key = {"PK": f"ORG#{org}", "SK": f"NEED#{claim['needId']}"}
            need = TABLE.get_item(Key=need_key).get("Item")
            if need:
                remaining = max(0, int(need["qty"])-int(claim["qty"]))
                TABLE.update_item(Key=need_key, UpdateExpression="SET #qty = :qty, #status = :status", ExpressionAttributeNames={"#qty": "qty", "#status": "status"}, ExpressionAttributeValues={":qty": remaining, ":status": "fulfilled" if remaining == 0 else "open"})
        return json_response(200, claim)
    if method == "GET" and path == "/unmet":
        org, _, _ = org_and_subject(event)
        rows = TABLE.query(KeyConditionExpression=boto3.dynamodb.conditions.Key("PK").eq(f"ORG#{org}") & boto3.dynamodb.conditions.Key("SK").begins_with("NEED#"))["Items"]
        return json_response(200, [row for row in rows if row.get("status") in ("open", "cancelled")])
    if method == "GET" and path == "/impact":
        org, _, _ = org_and_subject(event)
        rows = [row for row in org_items(org, "CLAIM#") if row.get("status") == "delivered"]
        needs_by_id = {row.get("id"): row for row in org_items(org, "NEED#")}
        ages = [int(row["claimAgeSeconds"]) for row in rows if row.get("claimAgeSeconds") is not None]
        return json_response(200, {
            "deliveredItems": sum(int(row.get("qty", 0)) for row in rows),
            "deliveredClaims": len(rows),
            "sheltersCovered": len({needs_by_id[row["needId"]].get("site") for row in rows
                                     if row.get("needId") in needs_by_id and needs_by_id[row["needId"]].get("site")}),
            "averageMinutesToClaim": round(sum(ages) / len(ages) / 60, 1) if ages else None,
        })
    if method == "GET" and path == "/alerts":
        org, subject, _ = org_and_subject(event)
        alerts = [row for row in org_items(org, "ALERT#") if row.get("targetUser") == subject and not row.get("readAt")]
        alerts.sort(key=lambda row: int(row.get("createdAt", 0)))
        return json_response(200, alerts[-20:])
    if method == "PATCH" and path.startswith("/alerts/"):
        alert_id = path.rsplit("/", 1)[-1]
        org, subject, _ = org_and_subject(event)
        matches = [row for row in org_items(org, "ALERT#") if row.get("id") == alert_id and row.get("targetUser") == subject]
        if not matches:
            return json_response(404, {"error": "Alert not found"})
        TABLE.update_item(
            Key={"PK": matches[0]["PK"], "SK": matches[0]["SK"]},
            UpdateExpression="SET readAt = :now",
            ExpressionAttributeValues={":now": int(time.time())},
        )
        return json_response(200, {"id": alert_id, "read": True})
    if method == "GET" and path == "/weather":
        weather = TABLE.get_item(Key={"PK": "PUBLIC", "SK": "WEATHER#DELHI"}).get("Item")
        return json_response(200, weather or {"city": "Delhi", "minimumC": None, "checkedAt": None, "areas": {}})
    if method == "POST" and path == "/needs/parse":
        if "Coordinator" not in groups:
            return json_response(403, {"error": "Coordinator role required"})
        body = json.loads(event.get("body") or "{}")
        message = str(body.get("text", "")).strip()
        if not message:
            return json_response(400, {"error": "Paste a shelter request first"})
        prompt = (
            "Extract a winter shelter request from the message. Return only valid JSON with keys "
            "itemType (Blankets or Jackets), qty (integer), site, address, recipientType "
            "(People shelter or Animal shelter), deadline (short string), urgency (integer 0-100). "
            "Use null for missing values; never invent a shelter name or quantity. Message: " + message
        )
        try:
            result = BEDROCK.invoke_model(
                modelId=os.environ["BEDROCK_MODEL_ID"],
                contentType="application/json",
                accept="application/json",
                body=json.dumps({
                    "anthropic_version": "bedrock-2023-05-31",
                    "max_tokens": 400,
                    "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}],
                }),
            )
            output = json.loads(result["body"].read())
            text = output.get("content", [{}])[0].get("text", "")
            parsed = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
            if parsed.get("itemType") not in ("Blankets", "Jackets"):
                parsed["itemType"] = "Blankets"
            if parsed.get("recipientType") not in ("People shelter", "Animal shelter"):
                parsed["recipientType"] = "People shelter"
            parsed["qty"] = max(1, min(10000, int(parsed.get("qty") or 1)))
            parsed["urgency"] = max(0, min(100, int(parsed.get("urgency") or 65)))
            return json_response(200, parsed)
        except Exception as error:
            print(f"Bedrock need parsing failed: {error}")
            return json_response(502, {"error": "Could not parse this message. Please fill the form manually."})
    if method == "POST" and path == "/geocode":
        body = json.loads(event.get("body") or "{}")
        address = str(body.get("address", "")).strip()
        if not address:
            return json_response(400, {"error": "Address is required"})
        result = LOCATION.search_place_index_for_text(
            IndexName=os.environ["PLACE_INDEX_NAME"], Text=address, MaxResults=1,
            FilterCountries=["IND"],
        )
        places = result.get("Results", [])
        if not places:
            return json_response(404, {"error": "Address not found"})
        place = places[0]["Place"]
        return json_response(200, {"address": place.get("Label", address), "lng": place["Geometry"]["Point"][0], "lat": place["Geometry"]["Point"][1]})
    if method == "POST" and path == "/route":
        body = json.loads(event.get("body") or "{}")
        try:
            start = [float(body["start"]["lng"]), float(body["start"]["lat"])]
            end = [float(body["end"]["lng"]), float(body["end"]["lat"])]
            result = LOCATION.calculate_route(
                CalculatorName=os.environ["ROUTE_CALCULATOR_NAME"],
                DeparturePosition=start, DestinationPosition=end, TravelMode="Car",
                IncludeLegGeometry=True,
            )
            leg = result["Legs"][0]
            return json_response(200, {"distanceKm": result["Summary"]["Distance"], "coordinates": leg["Geometry"]["LineString"]})
        except (KeyError, TypeError, ValueError, IndexError):
            return json_response(400, {"error": "Valid start and end coordinates are required"})
    if method == "PATCH" and path.startswith("/needs/"):
        if "Coordinator" not in groups:
            return json_response(403, {"error": "Coordinator role required"})
        org, _, _ = org_and_subject(event)
        need_id = path.rsplit("/", 1)[-1]
        body = json.loads(event.get("body") or "{}")
        need_key = {"PK": f"ORG#{org}", "SK": f"NEED#{need_id}"}
        need = TABLE.get_item(Key=need_key).get("Item")
        if not need:
            return json_response(404, {"error": "Need not found"})
        previous_qty = int(need.get("qty", 0))
        previous_status = need.get("status")
        status = body.get("status")
        if status:
            need["status"] = status
        if "qty" in body:
            need["qty"] = int(body["qty"])
        TABLE.put_item(Item=need)
        alerts_created = create_need_alerts(org, need, previous_qty, previous_status)
        need["alertsCreated"] = alerts_created
        return json_response(200, need)
    return json_response(404, {"error": "Not found"})
