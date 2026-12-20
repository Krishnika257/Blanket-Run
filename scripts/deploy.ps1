param(
  [string]$Region = "us-east-1",
  [string]$StackName = "blanket-run",
  [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..

if (-not (Get-Command aws -ErrorAction SilentlyContinue)) { throw "AWS CLI is required. Install AWS CLI v2 and run 'aws configure sso'." }
if (-not (Get-Command sam -ErrorAction SilentlyContinue)) { throw "AWS SAM CLI is required." }

sam build --template backend/template.yaml
sam deploy --stack-name $StackName --region $Region --resolve-s3 --capabilities CAPABILITY_IAM --parameter-overrides FrontendUrl=https://placeholder.invalid

$outputs = aws cloudformation describe-stacks --stack-name $StackName --region $Region --query "Stacks[0].Outputs" --output json | ConvertFrom-Json
$apiUrl = ($outputs | Where-Object OutputKey -eq ApiUrl).OutputValue
$poolId = ($outputs | Where-Object OutputKey -eq UserPoolId).OutputValue
$clientId = ($outputs | Where-Object OutputKey -eq UserPoolClientId).OutputValue
$coldWaveFunctionName = ($outputs | Where-Object OutputKey -eq ColdWaveFunctionName).OutputValue
$weatherResponsePath = [System.IO.Path]::GetTempFileName()
try {
  aws lambda invoke --function-name $coldWaveFunctionName --region $Region --cli-binary-format raw-in-base64-out --payload '{}' $weatherResponsePath | Out-Null
} finally {
  if (Test-Path -LiteralPath $weatherResponsePath) { Remove-Item -LiteralPath $weatherResponsePath }
}
$mapApiKey = $null
if (Test-Path .env.production) {
  $existingMapKey = Select-String -Path .env.production -Pattern '^VITE_LOCATION_MAP_API_KEY=(.+)$' | Select-Object -First 1
  if ($existingMapKey) { $mapApiKey = $existingMapKey.Matches[0].Groups[1].Value }
}
if (-not $mapApiKey) {
  $accountId = aws sts get-caller-identity --region $Region --query Account --output text
  $mapArn = "arn:aws:geo:${Region}:${accountId}:map/blanket-run-map"
  $restrictions = '{"AllowActions":["geo:GetMap*"],"AllowResources":["' + $mapArn + '"],"AllowReferers":["http://localhost:5173/*","https://*.amplifyapp.com/*"]}'
  $mapKeyResult = aws location create-key --key-name "blanket-run-map-web-$StackName" --no-expiry --restrictions $restrictions --region $Region --output json | ConvertFrom-Json
  $mapApiKey = $mapKeyResult.Key
}

@"
VITE_API_URL=$apiUrl
VITE_COGNITO_USER_POOL_ID=$poolId
VITE_COGNITO_USER_POOL_CLIENT_ID=$clientId
VITE_LOCATION_MAP_API_KEY=$mapApiKey
VITE_AWS_REGION=$Region
"@ | Set-Content .env.production

npm install
npm run build

if ($SkipFrontend) {
  Write-Host "Backend deployed. Frontend build created in dist/."
  exit
}

$appName = "blanket-run-web"
$appJson = aws amplify list-apps --region $Region --query "apps[?name=='$appName']|[0]" --output json | ConvertFrom-Json
if (-not $appJson) {
  $appJson = aws amplify create-app --name $appName --platform WEB --region $Region --output json | ConvertFrom-Json
}
$branchName = "main"
$branchJson = aws amplify list-branches --app-id $appJson.appId --region $Region --query "branches[?branchName=='$branchName']|[0]" --output json | ConvertFrom-Json
if (-not $branchJson) {
  aws amplify create-branch --app-id $appJson.appId --branch-name $branchName --region $Region | Out-Null
}

Compress-Archive -Path dist/* -DestinationPath dist.zip -Force
$deployment = aws amplify create-deployment --app-id $appJson.appId --branch-name $branchName --region $Region --output json | ConvertFrom-Json
curl.exe -X PUT -T dist.zip $deployment.fileUploadUrls.'{\"fileName\":\"dist.zip\"}'
aws amplify start-deployment --app-id $appJson.appId --branch-name $branchName --job-id $deployment.jobId --region $Region | Out-Null

Write-Host "Amplify app ID: $($appJson.appId)"
Write-Host "URL: https://main.$($appJson.defaultDomain)"
