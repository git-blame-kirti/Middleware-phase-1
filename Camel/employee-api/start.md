Terminal 1 — Database and Mailpit
docker start employee-db middleware-mailpit

Terminal 2 — Source API
From the original Camel project directory, with your Python virtual environment activated:
python -m uvicorn main:app --host 127.0.0.1 --port 8000

Terminal 3 — Destination API
python -m uvicorn destination.fault_target:app --host 127.0.0.1 --port 9083

Terminal 4 — Apache Camel
cd .\integrations\camel

$env:LAB_SOURCE_CLIENT_ID = "mweval"
$env:LAB_SOURCE_CLIENT_SECRET = "secret"

$env:LAB_TARGET_CLIENT_ID = "lab-destination"
$env:LAB_TARGET_CLIENT_SECRET = "lab-destination-secret"

camel run integration.camel.yaml attendance-batch.camel.yaml --profile=prod --port=8080

Terminal 5 — Camel frontend
From the original project root:
python -m uvicorn frontend.console:app --host 127.0.0.1 --port 5173


Start Camel
.\start-demo.cmd

Start WSO2
python wso2_launcher.py start


Stop WSO2
python wso2_launcher.py stop

WSO2 status
python wso2_launcher.py status

WSO2 destination DOWN
docker stop middleware-wso2-wso2-target-1

WSO2 destination UP
docker start middleware-wso2-wso2-target-1

Camel destination UP
python -m uvicorn destination.fault_target:app --host 127.0.0.1 --port 9083

Running Docker containers
docker ps

WSO2 runtime logs
docker logs --tail 100 middleware-wso2-wso2-mi-1