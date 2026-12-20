# Blanket Run

Blanket Run helps local collection points, shelters, NGOs and volunteers coordinate winter donations. It includes a mobile-first frontend, an AWS serverless backend, and a browser-local demo fallback with fictional Delhi seed data. In live mode, Cognito groups authorize API actions, DynamoDB stores shared records, and claims reserve stock transactionally.

## Run the prototype

Requirements: Node.js 20 or later.

```sh
npm install
npm run dev
```

Open the local URL Vite prints. To reset the demo, open browser developer tools and run `localStorage.removeItem('blanket-run-data')`, then refresh.

The local demo role switch shows a different workspace for each role. In live mode, the role comes from Cognito and the backend checks group membership. Local demo data stays in the current browser; live data is shared through the AWS API. The map and Bedrock features require a deployed AWS stack.

## Recommended AWS build path

Build one verified end to end flow first: a collection staff member logs a bundle, a coordinator posts a need, and a volunteer claims it. Then add real sign-in, live refresh, maps, weather and AI parsing. Keep the credentials and AWS resource identifiers in environment/configuration, never in source control.

### 1. Prepare AWS access

1. Sign in to the AWS account you will use for the hackathon. Turn on MFA for the account root user and use an IAM Identity Center user or least privilege IAM role for development.
2. Pick one AWS Region and use it consistently. Check that Cognito, Lambda, DynamoDB, API Gateway, Amplify, and (if needed) Bedrock are available there.
3. Install AWS CLI v2 and AWS SAM CLI. Run `aws configure sso` (recommended) or configure a named profile, then check it with `aws sts get-caller-identity --profile <profile>`.
4. Set an AWS budget alert before deploying. Credits and free tier eligibility vary by account and service; check the current AWS pricing pages before enabling paid features.

### 2. Create sign-in with Amazon Cognito

1. In Cognito, create a User Pool for Blanket Run, enable email sign-in and self-service sign-up, and create an app client for the browser. Do not create a client secret for a browser app.
2. Add groups named `Donor`, `CollectionStaff`, `Volunteer`, and `Coordinator`.
3. Create test users with fictional names and assign each to a group. Store `orgId` as a custom user attribute or derive it from a trusted server-side membership table; do not trust an `orgId` sent by the browser.
4. Configure the Vite app with the pool ID, app client ID, and region. Use Amplify Auth or Cognito's hosted UI for login. The frontend role switcher in this prototype is for demo navigation only and is not access control.

### 3. Create the data layer in DynamoDB

Create tables for `Stock`, `Needs`, `Claims`, and `Connections` (the last is only needed for WebSockets). Use a stable partition key such as `orgId` plus a sort key, or a single-table design if your team already knows it. Add a GSI that supports status and location/area queries. Keep an `availableQty` or status field on stock and `openQty` on needs. Enable DynamoDB point-in-time recovery only if your cost allowance supports it.

### 4. Build the API with Lambda and API Gateway

1. Create Python Lambda handlers for `POST /stock`, `POST /needs`, `PATCH /needs/{id}`, `GET /matches`, `POST /claims`, `POST /claims/{id}/pickup`, `POST /claims/{id}/deliver`, `GET /unmet`, and `GET /impact`.
2. Put API Gateway in front of the Lambdas and require the Cognito User Pool authorizer. Each handler checks the caller's group and resolves their `orgId` from trusted identity/membership data before reading or writing records.
3. Implement `can_match` on the server: item types must match; good condition can go to people or animal shelters; worn items can only go to animal shelters; both stock and need must be open.
4. Implement a claim as a DynamoDB `TransactWriteItems` operation: condition-check/update the stock only when still available and create the claim with `attribute_not_exists`. Return `409 just claimed` on a conditional failure. Set `expiresAt` to 20 minutes later and use a scheduled Lambda to release expired holds; DynamoDB TTL is cleanup, not an exact timer.
5. Use API Gateway throttling, request validation, structured CloudWatch logs, and least privilege Lambda IAM policies. Never allow the browser to write directly to DynamoDB.

### 5. Connect this frontend

1. Add a small API client module that sends the Cognito access token to API Gateway and maps server responses to the current UI model.
2. Replace the local seed state with API reads, keeping this local demo as a fallback for development. Add an explicit demo/live setting so users can tell which mode is active.
3. For a first deploy, poll `GET /matches`, stock, needs, and claims every five seconds. This is simpler to ship and works as a live-update fallback.
4. Host the Vite app with AWS Amplify Hosting. Connect the Git repository, set the build command to `npm run build`, output directory to `dist`, add the Cognito/API environment variables, and deploy. Add the Amplify domain to Cognito's allowed callback and sign-out URLs.

### 6. Add the optional layers in order

- **Live push:** DynamoDB Streams → Lambda → API Gateway WebSocket. Store connection IDs in DynamoDB and remove stale connections when a post fails.
- **Mid-route change alerts:** when a need changes, find active claims on it and notify in-app over WebSocket. Add SNS email/SMS only with clear opt-in.
- **Map and routes:** Amazon Location Service for maps/geocoding/routes after the core claim works. Keep a simple map and straight-line distance fallback.
- **Cold-wave boost:** EventBridge Scheduler invokes an hourly Lambda. Call Open-Meteo, then update urgency for the relevant areas when overnight lows are below 5°C. Show when the forecast was last checked.
- **Need text parsing:** a coordinator submits text to a Lambda which calls Amazon Bedrock and returns a draft form for human confirmation. Keep the plain form if model access is unavailable.
- **Proof photos:** issue short-lived S3 presigned uploads and store the object key on the delivery. Do not make the bucket public.

## Demo checklist

- Seed only fictional users, organizations, sites and donations.
- Show a worn bundle matching an animal shelter and a good bundle matching a people shelter.
- Use two browser sessions to race for one stock bundle; exactly one claim must succeed.
- Show the 20 minute hold, pickup, delivery, and the coordinator's updated unmet quantity.
- In the video, point out which parts run on AWS and show the working product flow. The event calls for a recorded demo under three minutes.

## AWS implementation in this repository

- `backend/template.yaml`: Cognito, four groups, DynamoDB table, API routes, claim Lambda, and one-minute EventBridge expiry Lambda.
- `backend/src/app.py`: authenticated API and DynamoDB `TransactWriteItems` claim flow.
- `backend/src/expiry.py`: releases expired claimed stock every minute.
- `backend/src/cold_wave.py`: hourly Open-Meteo checks for Delhi areas, urgency boosts below 5°C, and the timestamp shown in the app.
- `src/aws.js`: Cognito sign-in and authenticated API client.
- `POST /needs/parse`: coordinator-only Bedrock draft extraction. The user reviews and confirms the generated fields.
- `POST /geocode` and `POST /route`: Amazon Location address lookup and driving directions, with straight-line distance as the frontend fallback.
- `src/MapView.jsx`: MapLibre map rendered from an Amazon Location map style, with geocoded donation and need pins.
- `scripts/deploy.ps1`: deploy backend and manual Amplify Hosting deployment.
- `scripts/create_demo_users.ps1`: create one demo account for each Cognito group.
- `scripts/seed_backend.py`: seed fictional DynamoDB stock and shelter needs.
- Delivery proof photos use private S3 objects with five-minute presigned upload and view URLs. Volunteers attach a JPEG, PNG, or WebP photo after pickup; the API verifies the uploaded object before recording delivery.
- The coordinator Impact page reports delivered item quantities, distinct shelters reached, and average time from need posting to claim from persisted records.
- When a coordinator closes a need or reduces its quantity, active volunteers receive an in-app alert on the next five-second refresh. The interface includes a Hindi/English toggle.

## Deploy

Prerequisites: AWS CLI v2, AWS SAM CLI, an AWS account, Node.js 20+, and Cognito-capable AWS credentials.

```sh
aws configure sso
npm install
pwsh ./scripts/deploy.ps1 -Region us-east-1
pwsh ./scripts/create_demo_users.ps1 -Region us-east-1
python ./scripts/seed_backend.py us-east-1
npm run build
```

The deployment script writes `.env.production`, builds the Vite app, creates an Amplify Hosting app, and starts a manual deployment. Demo accounts use the temporary setup password shown by `create_demo_users.ps1` and are assigned to `Volunteer`, `Coordinator`, `CollectionStaff`, or `Donor` groups server-side.

## Project status

The repository contains the AWS implementation for Cognito authorization, DynamoDB, transactional claims, scheduled hold expiry, hourly weather urgency, Bedrock request parsing, Amazon Location maps/routes, and Amplify deployment automation. AWS account access and model access in the selected Bedrock Region are required to run live mode. The deploy script creates a map API key limited to map-read actions and localhost/Amplify referers. AWS account access is still required to publish the live instance. Local demo mode remains available when Vite environment variables are not configured.
