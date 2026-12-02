# Reproducing native checks

The primary day-to-day verification command is `python wso2_launcher.py verify` against the running Docker deployment. It creates synthetic test records and performs the repeatable integration/change checks without resetting source data.

The broader clean-lab harness is `../tests/run_native_validation.py`. It requires an **empty test data area**, and these separately downloaded test tools under `--tools-root`:

- `wso2mi-4.5.0/`: official MI 4.5.0 binary distribution, with the included JAR and Synapse artifacts deployed using `build.py --deploy`.
- `jdk-21.0.13.1+2/`: Temurin JDK 21 used in validation.
- `pg/usr/lib/postgresql/17/bin/`: native PostgreSQL 17 binaries and corresponding share/resources.
- `mailpit/mailpit`: Mailpit 1.34.0 Linux executable.
- Optional `chrome/usr/lib/chromium/chromium`: browser binary, needed only with `--browser`.

Run from the project root after installing the Python test dependencies and Node:

```bash
python integrations/wso2/tests/run_native_validation.py --tools-root /absolute/path/to/test-tools
```

It creates a fresh `pgdata` directory and destination SQLite database under that test-tools directory. An existing PostgreSQL data directory causes initialization to stop; it is not automatically wiped. Test services use local ports 55433, 8001, 9084, 8290, 5174, 8026 and 1025. Use a fresh extracted project/test-tools copy if those ports are already in use. Its verification directory is a test output location.

The optional Chromium pass was blocked in the hosted execution environment because creating Chromium's Unix-domain singleton socket was not permitted. The delivered console instead received a separate DOM/API test: all five views, live MI sync, captured evidence rendering, dialog open/close controls (with a DOM dialog shim) and no JavaScript errors. This is **not a pixel-level browser layout or accessibility certification**. A static, self-contained snapshot is provided as `console-preview.html`; its controls are intentionally inactive.

The final native integration verification and the 300-second scheduled run were completed separately from this browser limitation. Read the recorded JSON and text results, not just the illustrative static snapshot.
