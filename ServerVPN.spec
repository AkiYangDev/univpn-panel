# Build on Windows x64 in an isolated environment.
import sys
from pathlib import Path
from importlib import metadata
notices=[(str(Path(sys.base_prefix)/"LICENSE.txt"),"licenses/python")]
for name in ("bcrypt","cffi","comtypes","cryptography","invoke","paramiko","psutil","pycparser","PyNaCl","pywin32","pywinauto","six","pyinstaller"):
    dist=metadata.distribution(name)
    for f in dist.files:
        if ".dist-info/" in str(f) and f.name.lower().startswith(("license","copying","notice")):
            notices.append((str(dist.locate_file(f)), "licenses/"+name+"/"+str(f.parent)))
a = Analysis(['launcher.py'], datas=notices+[(x,'.') for x in ('index.html','ui.js','style.css','vpn.ico','notify.ps1')],
    hiddenimports=['watch','configure','panel','official','idle_worker','sshbridge','session','tray','win32timezone'],
    excludes=['pytest','numpy','matplotlib','IPython'])
pyz = PYZ(a.pure)
def entry(name, console):
    return EXE(pyz,a.scripts,[],exclude_binaries=True,name=name,console=console,icon='vpn.ico',upx=False)
gui = entry('ServerVPN',False)
worker = entry('ServerVPNWorker',True)
bundle = COLLECT(gui,worker,a.binaries,a.datas,name='ServerVPN',upx=False)
