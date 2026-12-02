"""Seed only an empty, isolated WSO2 source database."""
import subprocess,sys
from sqlalchemy import text
import utils
with utils.engine.connect() as conn:count=conn.execute(text('SELECT count(*) FROM employees')).scalar_one()
if count:print(f'Existing WSO2 source retained ({count} employees)')
else:subprocess.run([sys.executable,'seed.py','--no-batch-file','--all-pending'],check=True)
