"""Create local evaluation secrets once. Existing secrets/data are never replaced."""
import secrets,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
path=ROOT/'.env.wso2'
if path.exists():print('Using existing .env.wso2')
else:
 values={'WSO2_HOST_UID':str(os.getuid() if hasattr(os,'getuid') else 1000),'WSO2_SHARED_GID':str(os.getgid() if hasattr(os,'getgid') else 1000),'WSO2_DB_PASSWORD':secrets.token_hex(24),'WSO2_SOURCE_CLIENT_ID':'wso2-source','WSO2_SOURCE_CLIENT_SECRET':secrets.token_hex(24),'WSO2_TARGET_CLIENT_ID':'wso2-target','WSO2_TARGET_CLIENT_SECRET':secrets.token_hex(24),'WSO2_SOURCE_JWT_SECRET':secrets.token_hex(32),'WSO2_TARGET_JWT_SECRET':secrets.token_hex(32),'WSO2_CONTROL_KEY':secrets.token_hex(32)}
 with path.open('x',encoding='utf-8') as f:f.write('\n'.join(k+'='+v for k,v in values.items())+'\n')
 try:os.chmod(path,0o600)
 except OSError:pass
 print('Created local evaluation configuration')
for d in ['evidence','state']:
 folder=ROOT/'integrations/wso2'/d;folder.mkdir(exist_ok=True)
 try:os.chmod(folder,0o2770)
 except OSError:pass
