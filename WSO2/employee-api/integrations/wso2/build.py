"""Build the generic MI extension against the selected runtime, without Maven."""
import argparse,os,subprocess,shutil,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--mi-home',required=True,type=Path);p.add_argument('--deploy',action='store_true');a=p.parse_args()
plugins=a.mi_home/'wso2/components/plugins'
if not plugins.is_dir():raise SystemExit('Expected WSO2 MI 4.5.0 home (wso2/components/plugins missing)')
java_home=os.getenv('JAVA_HOME');javac=str(Path(java_home)/'bin/javac') if java_home else 'javac';jar=str(Path(java_home)/'bin/jar') if java_home else 'jar'
classes=ROOT/'build/classes';classes.mkdir(parents=True,exist_ok=True)
subprocess.run([javac,'--release','17','-cp',str(plugins/'*'),'-d',str(classes),*[str(f) for f in (ROOT/'java').rglob('*.java')]],check=True)
output=ROOT/'lib/wso2-evaluation-transport.jar';output.parent.mkdir(exist_ok=True)
subprocess.run([jar,'--create','--file',str(output),'-C',str(classes),'.'],check=True)
if a.deploy:
 shutil.copy2(output,a.mi_home/'lib'/output.name)
 shutil.copytree(ROOT/'synapse-configs',a.mi_home/'repository/deployment/server/synapse-configs',dirs_exist_ok=True)
print('Built '+str(output))
