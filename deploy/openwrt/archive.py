"""OpenWrt host service: retain a read handle while MusicBot removes its temp files."""
import ctypes
import hashlib
import os
from pathlib import Path
import queue
import re
import select
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
import uuid
import json
import nas_index

mount = '/mnt/vlog-home1'
share = Path('/opt/musicbot-go/nas-share.txt').read_text().strip()
lib = ctypes.CDLL(None, use_errno=True)
jobs = queue.Queue(maxsize=2)
extensions = {'.flac','.mp3','.m4a','.wav','.ogg','.opus','.aac','.ape','.alac'}


def directory():
    # Pin the checked mount. A lazy unmount must never redirect writes to flash.
    fd = os.open(mount, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        ident = next(x.split()[1] for x in Path(f'/proc/self/fdinfo/{fd}').read_text().splitlines()
                     if x.startswith('mnt_id:'))
        for row in Path('/proc/self/mountinfo').read_text().splitlines():
            left, right = row.split(' - ', 1)
            if (left.split()[0] == ident and left.split()[4] == mount and
                    right.split()[:2] == ['cifs',share] and 'rw' in left.split()[5].split(',')):
                break
        else:
            raise OSError('Home1 unavailable')
        for sub in ('Vlog','音乐素材'):
            try:
                os.mkdir(sub, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(sub, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def archive(src, name, meta=None):
    if meta:
        fd = directory()
        try:
            base = Path('/proc/self/fd')/str(fd)
            return nas_index.save(base,src,meta)['file']
        finally:
            os.close(fd)
    src.seek(0)
    digest = hashlib.file_digest(src,'sha256').hexdigest()
    label = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',Path(name).stem).strip('. ')
    label = label.encode()[:188].decode(errors='ignore')
    filename = f'{label} [{digest[:16]}]{Path(name).suffix.lower()}'
    fd = directory()
    tmp = uuid.uuid4().hex+'.part'
    try:
        def read_hash(item):
            with os.fdopen(os.open(item,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd),'rb') as f:
                return hashlib.file_digest(f,'sha256').hexdigest()
        try:
            if read_hash(filename) == digest:
                return filename
            raise OSError('conflict')
        except FileNotFoundError:
            pass
        src.seek(0)
        with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600,dir_fd=fd),'wb') as out:
            while block := src.read(1024*1024):
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if read_hash(tmp) != digest:
            raise OSError('checksum mismatch')
        os.rename(tmp,filename,src_dir_fd=fd,dst_dir_fd=fd)
        return filename
    finally:
        try:
            os.unlink(tmp,dir_fd=fd)
        except OSError:
            pass
        os.close(fd)


def lookup(conn, meta):
    with conn:
        try:
            fd = directory()
            try:
                base = Path('/proc/self/fd')/str(fd)
                if meta.get('op')=='list':
                    report=nas_index.markdown(base,meta.get('query',''))
                    data=json.dumps(report,ensure_ascii=False).encode()
                    for offset in range(0,len(data),16384):
                        conn.sendall(data[offset:offset+16384])
                    return
                d = nas_index.lookup(base,meta['mid'],meta['quality'])
                if d:
                    with (base/d['file']).open('rb') as src:
                        data = json.dumps(d,ensure_ascii=False).encode()
                        socket.send_fds(conn,[data],[src.fileno()] if d['size']<=50*1024**2 else [])
                    return
            finally:
                os.close(fd)
        except (OSError,ValueError,KeyError,TypeError):
            pass
        try:
            conn.send(b'{}')
        except OSError:
            pass


def writer():
    while True:
        src,name,reply,meta = jobs.get()
        if src is None:
            try:
                lookup(reply,meta)
            finally:
                jobs.task_done()
            continue
        try:
            with src:
                for delay in (0,5,15,40,60,120):
                    time.sleep(delay)
                    try:
                        filename = archive(src,name,meta)
                        print('saved and verified',os.fstat(src.fileno()).st_size,flush=True)
                        if reply is not None:
                            try:
                                reply.sendall(b'+'+filename.encode())
                            except OSError:
                                print('receipt expired',flush=True)
                        break
                    except OSError as e:
                        print('NAS retry',e.errno,flush=True)
                    except (ValueError,KeyError,TypeError):
                        print('NAS metadata or file conflict',flush=True)
                        break
                else:
                    print('NAS unavailable, copy missed',flush=True)
        finally:
            if reply is not None:
                reply.close()
            jobs.task_done()


def monitor(folder):
    fd = lib.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError('inotify')
    paths = {}
    held = {}
    received = {}
    endpoint = folder.parents[2]/'tmp/vlog-nas.sock' if folder.name=='cache' and folder.parent.name=='workdir' else folder.parent/'vlog-nas.sock'
    server = socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    def receive():
        conn,_ = server.accept()
        conn.settimeout(2)
        src = None
        try:
            if struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1] != 19071:
                return
            raw,fds,flags,_ = socket.recv_fds(conn,8192,1)
            if not fds:
                req = json.loads(raw)
                if isinstance(req,dict) and req.get('op') in ('lookup','list'):
                    jobs.put_nowait((None,None,conn,req))
                    conn=None
                return
            src = os.fdopen(fds[0],'rb')
            st = os.fstat(src.fileno())
            meta = json.loads(raw) if raw.startswith(b'{') else None
            name = meta['name'] if meta else raw.decode()
            if meta:
                nas_index.index_path(Path('/tmp'),meta['mid'],meta['quality'])
                meta['source']='Telegram'
                meta['format']=Path(name).suffix[1:].lower()
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != 19071 or st.st_size<=0
                    or name!=Path(name).name or Path(name).suffix.lower() not in extensions):
                return
            jobs.put_nowait((src,name,conn,meta))
            received[(st.st_dev,st.st_ino)] = time.monotonic()
            src = conn = None
        except (OSError,ValueError,KeyError,TypeError,queue.Full):
            print('receipt request failed',flush=True)
        finally:
            if src is not None:
                src.close()
            if conn is not None:
                conn.close()
    def watch(path):
        w = lib.inotify_add_watch(fd,os.fsencode(path),0x100|0x80|0x8|0x200|0x400)
        if w >= 0:
            paths[w] = path
    def capture(key,path):
        if path.suffix.lower() not in extensions:
            return
        try:
            src = os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb')
        except OSError:
            return
        st = os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 19071:
            src.close()
            return
        if key in held:
            held[key][0].close()
        held[key] = (src,path.name,time.monotonic())
    def submit(key):
        if key not in held:
            return
        src,name,_ = held.pop(key)
        st = os.fstat(src.fileno())
        if st.st_size > 0 and received.pop((st.st_dev,st.st_ino),None) is None:
            try:
                jobs.put_nowait((src,name,None,None))
                return
            except queue.Full:
                print('NAS queue full, copy missed',flush=True)
        src.close()
    try:
        if endpoint.is_socket():
            endpoint.unlink()
        server.bind(str(endpoint))
        os.chown(endpoint,19071,19071,follow_symlinks=False)
        os.chmod(endpoint,0o600,follow_symlinks=False)
        server.listen(4)
        watch(folder)
        if not paths:
            raise OSError('cache missing')
        print('watching bot cache',flush=True)
        while paths and folder.is_dir():
            ready = select.select([fd,server],[],[],1)[0]
            if server in ready:
                receive()
            if fd in ready:
                buf = os.read(fd,65536)
                while buf:
                    w,mask,_,n = struct.unpack('iIII',buf[:16])
                    name = os.fsdecode(buf[16:16+n].rstrip(b'\0'))
                    buf = buf[16+n:]
                    if w not in paths:
                        continue
                    parent = paths[w]
                    path = parent/name
                    if mask & 0x8000:
                        paths.pop(w,None)
                    elif parent == folder:
                        if name.isdecimal() and mask & 0x40000000:
                            if mask & 0x200:
                                submit(name)
                            elif path.is_dir():
                                watch(path)
                                for item in path.glob('*'):
                                    capture(name,item)
                        elif '-' in name and name.split('-')[0].isdecimal() and mask & 0x180:
                            capture(name.split('-')[0],path)
                    elif mask & 0x188:
                        capture(parent.name,path)
            for key,(_,_,ts) in list(held.items()):
                if time.monotonic()-ts > 12:
                    submit(key)
            for key,ts in list(received.items()):
                if time.monotonic()-ts > 300:
                    received.pop(key,None)
    finally:
        server.close()
        os.close(fd)
        for key in list(held):
            submit(key)


if __name__ == '__main__':
    threading.Thread(target=writer,daemon=True).start()
    if len(sys.argv)==2:
        monitor(Path(sys.argv[1]))
        jobs.join()
    else:
        while True:
            try:
                pid = subprocess.check_output(['docker','inspect','-f','{{.State.Pid}}','vlog-musicbot'],
                                              stderr=subprocess.DEVNULL,timeout=10).decode().strip()
                monitor(Path('/proc')/pid/'root/app/workdir/cache')
            except (OSError,subprocess.SubprocessError):
                pass
            time.sleep(3)
