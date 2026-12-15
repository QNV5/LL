"""Generate derived copies in an isolated working directory. Never modify the source."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from contextlib import closing

from archive_app.common import Error
from archive_app.paths import ROOT
from archive_app.storage import media


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS media_previews(
        asset_id TEXT PRIMARY KEY REFERENCES assets(id),status TEXT NOT NULL,info TEXT NOT NULL,
        poster BLOB,compatible BLOB,mime TEXT NOT NULL)""")


def executable():
    ffmpeg=shutil.which('ffmpeg')
    if ffmpeg: return ffmpeg
    local=ROOT/"build"/"preview-runtime"/"node_modules"/"@ffmpeg-installer"/"win32-x64"/"ffmpeg.exe"
    if local.is_file(): return str(local)
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError,RuntimeError) as exc:
        raise Error(422,'未找到 FFmpeg，请安装 imageio-ffmpeg 或将 ffmpeg 加入 PATH 后重试') from exc


def convert(source,kind):
    ffmpeg=executable()
    poster=source.with_name('poster.jpg')
    target=source.with_name('preview.mp4' if kind=='video' else 'preview.mp3')
    def run(args):
        result=subprocess.run([ffmpeg,'-nostdin','-hide_banner','-loglevel','info','-protocol_whitelist','file,pipe',
              '-format_whitelist','gif,image2,image2pipe,png_pipe,jpeg_pipe,webp_pipe,mp3,wav,ogg,mov,matroska,webm',
              '-i',str(source),'-threads','2','-map_metadata','-1',*args],capture_output=True,
              timeout=180,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode: raise Error(422,'无法解码该文件或生成兼容预览')
        return result.stderr.decode(errors='replace')
    if kind!='audio':
        log=run(['-frames:v','1','-vf',"scale='min(640,iw)':'min(640,ih)':force_original_aspect_ratio=decrease",str(poster)])
        if not poster.exists(): raise Error(422,'未提取到可用画面')
    if kind=='video':
        log=run(['-vf',"scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease,pad=ceil(iw/2)*2:ceil(ih/2)*2",
                 '-c:v','libx264','-preset','veryfast','-crf','25','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',
                 '-fs','200M',str(target)])
    elif kind=='audio':
        log=run(['-vn','-c:a','libmp3lame','-b:a','128k','-fs','100M',str(target)])
    if target.exists() and target.stat().st_size >= (200 if kind=='video' else 100)*media.MIB:
        raise Error(422,'兼容预览超过大小限制')
    data=log.split('Output #')[0]
    size=re.search(r'Video:.*?\b(\d{1,6}x\d{1,6})\b',data)
    duration=re.search(r'Duration: (\d+:\d+:\d+\.\d+)',data)
    info=' · '.join(m[1] for m in (size,duration if kind!='image' else None) if m)
    return (info,poster.read_bytes() if poster.exists() else None,
            target.read_bytes() if target.exists() else None,{'audio':'audio/mpeg','video':'video/mp4','image':'image/jpeg'}[kind])


def process(connect,p,aid):
    with tempfile.TemporaryDirectory() as folder:
        source=Path(folder)/'original'
        with closing(connect()) as db:
            media.project(db,p,True)
            row=db.execute('SELECT file_id,mime FROM assets WHERE project_id=? AND id=? AND deleted_at IS NULL',(p,aid)).fetchone()
            if not row: raise Error(404,'资源不可用')
            with db.blobopen('asset_files','content',row[0],readonly=True) as blob,source.open('wb') as out:
                shutil.copyfileobj(blob,out,media.MIB)
        try:
            info,poster,compatible,mime=convert(source,row[1].split('/')[0])
            status='ready'
        except (Error,subprocess.TimeoutExpired,OSError) as exc:
            status='failed'
            info=str(exc) if isinstance(exc,Error) else '生成超时或读写失败'
            poster=compatible=None
            mime=''
        with closing(connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            media.project(db,p,True)
            db.execute('INSERT OR REPLACE INTO media_previews VALUES(?,?,?,?,?,?)',(aid,status,info,poster,compatible,mime))
        return {'status':status,'info':info}


def serve(handler,db,p,aid,kind):
    media.project(db,p)
    field='poster' if kind=='poster' else 'compatible'
    row=db.execute(f"""SELECT d.rowid,length(d.{field}),d.mime FROM media_previews d JOIN assets a ON a.id=d.asset_id
        WHERE a.project_id=? AND a.id=? AND a.deleted_at IS NULL AND d.{field} IS NOT NULL""",(p,aid)).fetchone()
    if not row: raise Error(404,'预览尚未生成')
    return media.stream_content(handler,db,'media_previews',field,row[0],row[1],'image/jpeg' if field=='poster' else row[2])
