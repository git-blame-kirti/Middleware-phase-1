# Start here — WSO2 edition

The complete project now contains a separate WSO2 implementation of all four POCs. Your Camel implementation is retained.

1. Extract into a **new directory** and open `employee-api`.
2. Start Docker Desktop (Linux containers).
3. Double-click **start-wso2.cmd**.
4. Open **http://localhost:5174** after the three services show UP.

Scheduling is disabled at startup. Your first attendance run is manual; the page limit is 50.

Read these in order:

- `integrations/wso2/README.md` — setup, behavior, troubleshooting and implementation details.
- `integrations/wso2/docs/DEMO_GUIDE.md` — presentation sequence and what to say.
- `integrations/wso2/docs/EVALUATION.md` — requirements, comparison and evidence.
- `integrations/wso2/verification/TEST_REPORT.md` — actual verification and remaining target-environment checks.

Use `python wso2_launcher.py stop` to stop WSO2 without deleting records. Use your existing Camel launchers to run Camel separately.
