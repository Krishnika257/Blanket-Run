import boto3
import sys
import json
import time
from decimal import Decimal

def clean(item):
    return json.loads(json.dumps(item), parse_float=Decimal)

region = sys.argv[1] if len(sys.argv) > 1 else "us-east-1"
table = boto3.resource("dynamodb", region_name=region).Table("blanket-run")

stock = [
 {"id":"stk-01","site":"Lajpat Nagar Community Hub","itemType":"Blankets","qty":24,"condition":"Good","address":"Central Market, Lajpat Nagar, Delhi","lat":28.5677,"lng":77.2433},
 {"id":"stk-02","site":"Karol Bagh Collection Point","itemType":"Blankets","qty":12,"condition":"Worn","address":"Ajmal Khan Road, Karol Bagh, Delhi","lat":28.6514,"lng":77.1907},
 {"id":"stk-03","site":"Saket Warmth Depot","itemType":"Jackets","qty":18,"condition":"Good","address":"Press Enclave Road, Saket, Delhi","lat":28.5245,"lng":77.2066}
]
needs = [
 {"id":"need-01","site":"Nayi Disha Night Shelter","recipientType":"People shelter","itemType":"Blankets","qty":20,"deadline":"Today, 8:00 PM","urgency":94,"createdAt":int(time.time()),"address":"Kashmere Gate, Delhi","lat":28.6675,"lng":77.2280},
 {"id":"need-02","site":"Paws & Peace Rescue","recipientType":"Animal shelter","itemType":"Blankets","qty":15,"deadline":"Today, 9:00 PM","urgency":79,"createdAt":int(time.time()),"address":"Saket, Delhi","lat":28.5245,"lng":77.2066}
]
for row in stock:
    table.put_item(Item=clean({"PK":"ORG#org-hub","SK":"STOCK#"+row["id"],"GSI1PK":"STOCK","GSI1SK":"available#"+row["id"],"status":"available","orgId":"org-hub",**row}))
for row in needs:
    table.put_item(Item=clean({"PK":"ORG#org-hub","SK":"NEED#"+row["id"],"GSI1PK":"NEED","GSI1SK":"open#"+row["id"],"status":"open","orgId":"org-hub",**row}))
print("Seeded Blanket Run DynamoDB data")
