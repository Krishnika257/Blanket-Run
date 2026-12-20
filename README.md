# Blanket Run

**Winter relief, matched and delivered.**

Blanket Run helps community donors, collection points, shelters, coordinators, and volunteers move winter items to people and animal shelters that need them. The project is designed around Delhi and includes a browser demo plus an AWS serverless implementation for shared, authenticated use.

> **Live demo:** Pending deployment to the team’s AWS account. The deploy script prints the Amplify URL after publishing.

## What it does

- **Match donations to needs.** Match blankets and jackets by item type, condition, recipient, quantity, urgency, and distance. Worn items are only matched to animal shelters.
- **Reserve a bundle safely.** A volunteer’s claim is written using DynamoDB `TransactWriteItems`; competing claims cannot both reserve the same stock. Holds expire after 20 minutes and a scheduled Lambda releases expired claims.
- **Coordinate delivery.** Volunteers confirm pickup, then attach a delivery photo in live mode. The API checks the private S3 upload before recording the delivery.
- **Respond to changing needs.** Coordinators can adjust or close a request; volunteers with active claims receive an in-app alert on the next five-second refresh.
- **Prioritize cold areas.** An hourly Lambda gets Delhi-area forecasts from Open-Meteo and increases open-need urgency when the forecast falls below 5°C. The app shows the latest check.
- **Turn messages into drafts.** Coordinators can paste a WhatsApp-style request. Bedrock proposes form fields for a human to review before publishing.
- **Map collection and shelter locations.** Amazon Location provides map tiles, address geocoding, and driving routes, with straight-line distance as a fallback.
- **Track outcomes.** The coordinator dashboard reports delivered item quantities, distinct shelter sites reached, and average time from a need being posted to a claim.
- **Use it on mobile.** The interface has a responsive mobile layout and English/Hindi language toggle.

## Product flow

1. Collection staff record available stock; coordinators post shelter needs.
2. Volunteers review nearby matches and claim a bundle. A 20-minute hold prevents another volunteer from claiming it.
3. The volunteer confirms pickup, follows the route, and uploads a proof photo before marking delivery complete in live mode.
4. The API updates the claim, stock, and remaining need. Coordinators can review delivery totals and proof photos.

## Architecture

```mermaid
flowchart LR
  U[Browser: React + Vite] --> A[Amazon Cognito]
  U --> H[AWS Amplify Hosting]
  U --> G[API Gateway HTTP API]
  G --> L[Python Lambda API]
  L --> D[(DynamoDB)]
  L --> S[(Private S3 proof bucket)]
  L --> B[Amazon Bedrock]
  L --> M[Amazon Location Service]
  E[EventBridge schedules] --> X[Expiry Lambda]
  E --> C[Cold-wave Lambda]
  C --> O[Open-Meteo]
  X --> D
  C --> D
```

The API validates Cognito group membership on the server. The browser never writes directly to DynamoDB. Live screens poll the API every five seconds; WebSocket push is not implemented.

## Technology

| Area | Service or tool |
| --- | --- |
| Frontend | React, Vite, MapLibre GL |
| Authentication | Amazon Cognito User Pool and groups |
| API | API Gateway HTTP API and Python Lambda |
| Shared records and claims | Amazon DynamoDB |
| Delivery photos | Private Amazon S3 bucket with short-lived presigned URLs |
| Scheduled work | Amazon EventBridge and Lambda |
| AI request parsing | Amazon Bedrock |
| Maps, geocoding, routes | Amazon Location Service |
| Weather data | Open-Meteo |
| Hosting | AWS Amplify Hosting |

## Run the local demo

Requirements: Node.js 20 or later.

```sh
npm install
npm run dev
```

Open the Vite URL shown in the terminal. Without AWS environment configuration, the app runs with fictional Delhi data stored in the current browser. The local role switcher is for trying the different workspaces; it is not an access-control mechanism. Local demo delivery can be marked complete without a photo.

To reset local demo data, run this in the browser console and refresh:

```js
localStorage.removeItem('blanket-run-data')
```

To check the production bundle locally:

```sh
npm run build
npm run preview
```

## Deploy to AWS

Deployment requires AWS CLI v2, AWS SAM CLI, Node.js 20+, Python 3, and access to the team’s AWS account. Bedrock model access must also be enabled in the selected region for request parsing.

Configure the AWS profile, then deploy the backend and frontend:

```powershell
aws configure sso
pwsh ./scripts/deploy.ps1 -Region us-east-1
```

The script deploys the SAM stack, generates the ignored `.env.production` file from stack outputs, builds the frontend, and starts a manual Amplify deployment. It prints the Amplify URL; open it after the deployment job succeeds. The script’s `-SkipFrontend` option deploys only the backend and creates a local `dist/` build.

Create the four demo users and seed fictional data after the stack is deployed:

```powershell
pwsh ./scripts/create_demo_users.ps1 -Region us-east-1
python ./scripts/seed_backend.py us-east-1
```

Demo users are assigned server-side to the `Donor`, `CollectionStaff`, `Volunteer`, and `Coordinator` Cognito groups. Use the temporary password shown by the user-creation script only for the demo accounts.

## Submission demo checklist

- Show a donation matched to a people shelter and worn stock matched to an animal shelter.
- Open two volunteer sessions and race them for one bundle; one should win and the other should see that it was just claimed.
- Show pickup, proof-photo upload, completion, and the updated remaining need.
- Reduce or close a need as a coordinator and show the volunteer alert.
- Show the Impact page and, if available in the deployed account, the cold-wave card, Bedrock draft, and live map route.
- Use fictional records and accounts in screenshots or recordings. Never include AWS credentials or real personal information.

## Repository map

- `src/main.jsx` — application screens, demo state, and live API flows
- `src/i18n.js` — English/Hindi translations
- `src/MapView.jsx` — Amazon Location map, pins, route, and activity list
- `src/aws.js` — Cognito sign-in and authenticated API client
- `backend/template.yaml` — Cognito, API, DynamoDB, S3, Location, and scheduled Lambda resources
- `backend/src/app.py` — role-checked API, transactional claims, proof uploads, impact, and alerts
- `backend/src/expiry.py` — scheduled release of expired holds
- `backend/src/cold_wave.py` — hourly Open-Meteo forecast and urgency update
- `scripts/deploy.ps1` — backend and Amplify deployment
- `scripts/create_demo_users.ps1` — Cognito demo user setup
- `scripts/seed_backend.py` — fictional DynamoDB seed data
