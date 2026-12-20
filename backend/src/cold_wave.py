import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import urlopen
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
AREAS = {
    "North Delhi": (28.67, 77.22),
    "Central Delhi": (28.63, 77.22),
    "South Delhi": (28.55, 77.22),
    "West Delhi": (28.65, 77.10),
}


def clean(item):
    # DynamoDB (boto3 resource) floats accept nahi karta, isliye floats ko Decimal me badlo
    return json.loads(json.dumps(item), parse_float=Decimal)


def fetch_low(latitude, longitude):
    query = urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "daily": "temperature_2m_min",
        "forecast_days": 2,
        "timezone": "Asia/Kolkata",
    })
    with urlopen(f"https://api.open-meteo.com/v1/forecast?{query}", timeout=10) as response:
        payload = json.loads(response.read())
    mins = payload.get("daily", {}).get("temperature_2m_min", [])
    return min((float(value) for value in mins if value is not None), default=None)


def handler(event, context):
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    area_weather = {}
    with ThreadPoolExecutor(max_workers=len(AREAS)) as pool:
        jobs = {pool.submit(fetch_low, *coordinates): name for name, coordinates in AREAS.items()}
        for future in as_completed(jobs):
            area = jobs[future]
            try:
                area_weather[area] = future.result()
            except Exception as error:
                print(f"Weather request failed for {area}: {error}")
                area_weather[area] = None
    items = []
    response = TABLE.scan(FilterExpression=Attr("PK").begins_with("ORG#"))
    items.extend(response.get("Items", []))
    while response.get("LastEvaluatedKey"):
        response = TABLE.scan(
            FilterExpression=Attr("PK").begins_with("ORG#"),
            ExclusiveStartKey=response["LastEvaluatedKey"],
        )
        items.extend(response.get("Items", []))

    updated = 0
    for need in items:
        if not str(need.get("SK", "")).startswith("NEED#") or need.get("status") != "open":
            continue
        lat, lng = float(need.get("lat", 28.6139)), float(need.get("lng", 77.2090))
        area = min(AREAS, key=lambda name: (lat - AREAS[name][0]) ** 2 + (lng - AREAS[name][1]) ** 2)
        low = area_weather[area]
        base = int(need.get("baseUrgency", need.get("urgency", 50)))
        boost = 20 if low is not None and low < 5 else 0
        urgency = min(100, base + boost)
        if int(need.get("urgency", 50)) != urgency or need.get("baseUrgency") is None:
            TABLE.update_item(
                Key={"PK": need["PK"], "SK": need["SK"]},
                UpdateExpression="SET urgency = :urgency, baseUrgency = :base",
                ExpressionAttributeValues={":urgency": urgency, ":base": base},
            )
            updated += 1

    lowest = min((value for value in area_weather.values() if value is not None), default=None)
    weather = {
        "city": "Delhi",
        "areas": {name: {"minimumC": value, "boosted": value is not None and value < 5} for name, value in area_weather.items()},
        "minimumC": lowest,
        "boostApplied": any(value is not None and value < 5 for value in area_weather.values()),
        "checkedAt": checked_at,
        "needsUpdated": updated,
    }
    # DynamoDB me Decimal-converted copy save karo, Lambda ko normal (float) dict return karo
    TABLE.put_item(Item={"PK": "PUBLIC", "SK": "WEATHER#DELHI", **clean(weather)})
    return weather