param(
  [string]$Region = "us-east-1",
  [string]$StackName = "blanket-run",
  [string]$Password = "BlanketRun123!"
)

$ErrorActionPreference = "Stop"
$outputs = aws cloudformation describe-stacks --stack-name $StackName --region $Region --query "Stacks[0].Outputs" --output json | ConvertFrom-Json
$poolId = ($outputs | Where-Object OutputKey -eq UserPoolId).OutputValue

$users = @(
  @{Email="volunteer@blanketrun.demo";Group="Volunteer"},
  @{Email="coordinator@blanketrun.demo";Group="Coordinator"},
  @{Email="staff@blanketrun.demo";Group="CollectionStaff"},
  @{Email="donor@blanketrun.demo";Group="Donor"}
)

foreach ($user in $users) {
  $exists = aws cognito-idp admin-get-user --user-pool-id $poolId --username $user.Email --region $Region 2>$null
  if (-not $exists) {
    aws cognito-idp admin-create-user --user-pool-id $poolId --username $user.Email --temporary-password $Password --user-attributes "Name=email,Value=$($user.Email)" "Name=email_verified,Value=true" "Name=custom:orgId,Value=org-hub" --region $Region | Out-Null
  }
  aws cognito-idp admin-set-user-password --user-pool-id $poolId --username $user.Email --password $Password --permanent --region $Region | Out-Null
  aws cognito-idp admin-add-user-to-group --user-pool-id $poolId --username $user.Email --group-name $user.Group --region $Region | Out-Null
}

Write-Host "Demo users created with password: $Password"
