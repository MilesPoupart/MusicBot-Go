"""Portable QQ Music index for an SMB directory. No credentials or signed links."""
import csv
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections import Counter
from pathlib import Path


def markdown(base, query=''):
    """List only audio present on this share. No full audio reads per listing."""
    def clean(x):
        return ' '.join(str(x).split())

    def cell(x):
        return re.sub(r'([\\|`*_\[\]<>~])',r'\\\1',clean(x))

    files = {p.name:p.stat().st_size for p in base.iterdir()
             if p.suffix.lower() in ('.flac','.mp3','.wav','.m4a','.ogg','.aac','.ape','.opus','.alac')
             and not p.is_symlink() and p.is_file()}
    folder = base/'索引'
    rows = []
    if folder.is_dir() and not folder.is_symlink():
        for p in folder.iterdir():
            if not p.name.startswith('qqmusic-') or p.suffix!='.json' or p.is_symlink() or p.stat().st_size>32768:
                continue
            try:
                d = json.loads(p.read_text('utf8'))
                if files.get(d['file'])!=d['size'] or index_path(base,d['mid'],d['quality'])!=p:
                    continue
                files.pop(d['file'])
                rows.append(d)
            except (ValueError,KeyError,TypeError):
                continue
    for name,size in files.items():
        rows.append(dict(title=Path(name).stem,artist='未匹配',size=size,file=name,format=Path(name).suffix[1:]))
    terms=clean(query).casefold().split()
    rows=[d for d in rows if all(term in ' '.join(str(d.get(k,'')) for k in
           ('title','artist','album','mid','file','format','quality')).casefold() for term in terms)]
    counts=Counter(clean(d.get('artist','')) for d in rows)
    rows.sort(key=lambda d:(-counts[clean(d.get('artist',''))],clean(d.get('artist','')).casefold(),clean(d.get('title','')).casefold()))
    summary=f"{len(rows)} 首 · {sum(d['size'] for d in rows)/1048576:.2f} MiB"
    lines=['# NAS 音乐素材清单','',summary,'',r'目录 `R:\Vlog\音乐素材`','']
    if query:
        lines.extend(['筛选词 '+cell(query),''])
    lines.extend(['| 序号 | 歌曲 | 歌手 | 专辑 | 时长 | 格式及音质 | 大小 MiB | QQ 音乐 MID | 文件名 |',
                  '| ---: | --- | --- | --- | ---: | --- | ---: | --- | --- |'])
    preview=[]
    for i,d in enumerate(rows,1):
        mid=d.get('mid','')
        title=cell(d.get('title',''))
        artist=clean(d.get('artist',''))
        seconds=int(d.get('duration') or 0)
        duration=f'{seconds//60}:{seconds%60:02d}' if seconds else '—'
        if mid:
            title=f'[{title}](https://y.qq.com/n/ryqq/songDetail/{mid})'
        spec=cell(d.get('format','')).upper()+' '+cell(d.get('quality',''))
        lines.append(f"| {i} | {title} | {cell(artist)} | {cell(d.get('album',''))} | {duration} | {spec} | {d['size']/1048576:.2f} | {mid} | {cell(d['file'])} |")
        if i<=15:
            preview.append(f"{i} · {clean(d.get('title',''))} — {artist}")
    return dict(summary=summary, count=len(rows), preview=preview, markdown='\n'.join(lines)+'\n')


def catalog(base):
    """A display-only spreadsheet. Per-track JSON remains authoritative."""
    part = base/(uuid.uuid4().hex+'.part')
    try:
        with part.open('x',encoding='utf-8-sig',newline='') as out:
            w=csv.writer(out)
            w.writerow(['歌曲','歌手','专辑','QQ音乐 MID','音质','格式','时长（秒）','采样率（Hz）','大小（MiB）','来源','文件名','SHA-256','歌曲链接'])
            for index in sorted((base/'索引').glob('qqmusic-*.json')):
                if index.is_symlink() or index.stat().st_size>32768:
                    continue
                try:
                    d=json.loads(index.read_text('utf8'))
                    values=[d.get(k,'') for k in ('title','artist','album','mid','quality','format','duration','rate')]
                    values.extend([round(d['size']/1048576,2),d['source'],d['file'],d['sha256'],d['url']])
                except (ValueError,KeyError,TypeError,AttributeError):
                    continue
                w.writerow(["'"+x if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@')) else x for x in values])
        part.replace(base/'音乐素材清单.csv')
    finally:
        part.unlink(missing_ok=True)


def index_path(base, mid, quality):
    if (not re.fullmatch('[0-9A-Za-z]{14}',mid) or
            quality not in ('standard','high','lossless','hires')):
        raise ValueError('无效的曲目或音质')
    folder = base/'索引'
    if folder.is_symlink():
        raise ValueError('索引目录不可为链接')
    return folder/f'qqmusic-{mid}-{quality}.json'


def lookup(base, mid, quality):
    index = index_path(base,mid,quality)
    if not index.exists():
        return None
    if index.is_symlink() or index.stat().st_size > 32768:
        raise ValueError('无效索引')
    d = json.loads(index.read_text('utf8'))
    name = d['file']
    if (d['platform']!='qqmusic' or d['mid']!=mid or d['quality']!=quality or
            not re.fullmatch(r'[^/\\:\x00-\x1f]+\.(flac|mp3|m4a|ogg|aac|wav|opus)',name) or
            (quality in ('lossless','hires') and not name.endswith('.flac'))):
        raise ValueError('曲目索引不匹配')
    p = base/name
    if p.is_symlink():
        raise ValueError('音频不可为链接')
    if not p.exists():
        return None
    with p.open('rb') as src:
        if (p.stat().st_size!=d['size'] or hashlib.file_digest(src,'sha256').hexdigest()!=d['sha256']):
            raise ValueError('NAS 音频校验失败')
    return d


def save(base, src, meta, expected=None, existing=None):
    mid, quality = meta['mid'],meta['quality']
    index = index_path(base,mid,quality)
    index.parent.mkdir(exist_ok=True)
    lock = index.with_suffix('.lock')
    for n in range(81):
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if n==80:
                raise OSError('曲目正在归档')
            time.sleep(.25)
    tmp = base/(uuid.uuid4().hex+'.part')
    part = index.with_suffix('.part')
    try:
        hit = lookup(base,mid,quality)
        if hit:
            return hit
        ext = meta['format'].lower().lstrip('.')
        if ext not in ('flac','mp3','m4a','ogg','aac','wav','opus'):
            raise ValueError('音频格式不支持')
        src.seek(0)
        if quality in ('lossless','hires') and (ext!='flac' or src.read(4)!=b'fLaC'):
            raise ValueError('无损音频头不匹配')
        src.seek(0)
        digest = hashlib.file_digest(src,'sha256').hexdigest()
        if expected and expected!=digest:
            raise ValueError('本机文件校验失败')
        label = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',meta['artist']+' - '+meta['title'])
        label = label.encode()[:176].decode(errors='ignore').strip('. ')
        suffix = '' if quality=='lossless' else ' '+quality
        target = existing or base/f'{label} [{mid}]{suffix}.{ext}'
        if target.parent!=base or target.is_symlink():
            raise ValueError('目标路径错误')
        if not target.exists():
            src.seek(0)
            with tmp.open('xb') as out:
                shutil.copyfileobj(src,out,1024*1024)
                out.flush()
                os.fsync(out.fileno())
            with tmp.open('rb') as check:
                if hashlib.file_digest(check,'sha256').hexdigest()!=digest:
                    raise ValueError('写入校验失败')
            if not target.exists():
                tmp.rename(target)
        with target.open('rb') as check:
            if hashlib.file_digest(check,'sha256').hexdigest()!=digest:
                raise ValueError('同名文件冲突，已保留原件')
        d = {k:meta[k] for k in ('artist','title','album','duration','rate','bitrate','bits','source') if k in meta}
        d.update(platform='qqmusic', mid=mid, quality=quality, format=ext, file=target.name,
                 size=target.stat().st_size,sha256=digest, indexedUTC=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                 url='https://y.qq.com/n/ryqq/songDetail/'+mid)
        part.write_text(json.dumps(d,ensure_ascii=False,indent=2),'utf8')
        part.replace(index)
        try:
            catalog(base)
        except OSError:
            # An open Excel workbook can block replacement on SMB.
            pass
        return d
    finally:
        try:
            tmp.unlink(missing_ok=True)
            part.unlink(missing_ok=True)
        finally:
            lock.rmdir()
