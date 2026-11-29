from pathlib import Path
import tarfile,json,hashlib,datetime,shutil,subprocess,os,py_compile
root=Path('/var/www/handpan')
stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
stage=Path('/tmp')/('handpan-workbench-'+stamp)
stage.mkdir()
with tarfile.open('/tmp/handpan-workbench-deploy.tar.gz') as archive:
    for member in archive.getmembers():
        dest=(stage/member.name).resolve()
        if not dest.is_relative_to(stage) or not member.isfile():
            raise RuntimeError('Unexpected archive entry')
    archive.extractall(stage)
manifest=json.loads((stage/'deploy-manifest.json').read_text())
for rel,digest in manifest.items():
    assert (root/rel).resolve().is_relative_to(root)
    assert hashlib.sha256((stage/rel).read_bytes()).hexdigest()==digest,rel
py_compile.compile(str(stage/'server/serve_auth.py'),doraise=True)
backup=root/'_bak'/('workbench-'+stamp)
backup.mkdir(parents=True)
created=[]
for rel in manifest:
    dest=root/rel
    if dest.exists():
        old=backup/rel;old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(dest,old)
    else: created.append(rel)
(backup/'created.json').write_text(json.dumps(created))
(backup/'manifest.json').write_text(json.dumps(manifest))
try:
    for rel in sorted(manifest,key=lambda s:(s=='web/index.html',s)):
        dest=root/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        temp=dest.with_name(dest.name+'.workbench-new')
        shutil.copy2(stage/rel,temp);os.replace(temp,dest)
    subprocess.run(['sudo','-n','systemctl','restart','handpan-web.service'],check=True)
    subprocess.run(['sudo','-n','systemctl','is-active','--quiet','handpan-web.service'],check=True)
except Exception:
    for rel in manifest:
        if (backup/rel).exists(): shutil.copy2(backup/rel,root/rel)
        elif rel in created and (root/rel).is_file(): (root/rel).unlink()
    subprocess.run(['sudo','-n','systemctl','restart','handpan-web.service'],check=False)
    raise
print('DEPLOYED',len(manifest),'files; BACKUP',backup)
