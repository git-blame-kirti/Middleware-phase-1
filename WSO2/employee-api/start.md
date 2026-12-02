> Current operational demo: see `DEMO_GUIDE.md` in the project root. Use `start-demo.cmd` for the seeded demonstration. The older instructions below are historical; do not reset the existing database.

# Start the current demonstration release

Double-click `start-demo.cmd` in this directory after stopping any old service terminals and starting Docker Desktop. Use the existing database and virtual environment. See `DEMO_GUIDE.md` for installation, the browser-only demonstration sequence, scheduler settings and manual fallback.

The destination must be `destination.fault_target:app` to enable the browser fault controller. Normal delivery remains the default.
