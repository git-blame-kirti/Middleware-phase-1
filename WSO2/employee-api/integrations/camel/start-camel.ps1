$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not $env:LAB_SOURCE_CLIENT_ID) { $env:LAB_SOURCE_CLIENT_ID='mweval' }
if (-not $env:LAB_SOURCE_CLIENT_SECRET) { $env:LAB_SOURCE_CLIENT_SECRET='secret' }
if (-not $env:LAB_TARGET_CLIENT_ID) { $env:LAB_TARGET_CLIENT_ID='lab-destination' }
if (-not $env:LAB_TARGET_CLIENT_SECRET) { $env:LAB_TARGET_CLIENT_SECRET='lab-destination-secret' }
camel run integration.camel.yaml attendance-batch.camel.yaml --profile=prod --port=8080
