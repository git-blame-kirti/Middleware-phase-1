@echo off
setlocal
cd /d "%~dp0integrations\camel"
if not defined LAB_SOURCE_CLIENT_ID set "LAB_SOURCE_CLIENT_ID=mweval"
if not defined LAB_SOURCE_CLIENT_SECRET set "LAB_SOURCE_CLIENT_SECRET=secret"
if not defined LAB_TARGET_CLIENT_ID set "LAB_TARGET_CLIENT_ID=lab-destination"
if not defined LAB_TARGET_CLIENT_SECRET set "LAB_TARGET_CLIENT_SECRET=lab-destination-secret"
call camel run integration.camel.yaml attendance-batch.camel.yaml --profile=prod --port=8080
pause
