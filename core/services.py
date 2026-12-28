import json, mimetypes, os, subprocess, uuid, math
from pathlib import Path
from django.conf import settings
from django.db.models import Q, Sum
from django.http import Http404
from .models import Media, Upload, Avatar, MediaShare

DERIVED_RESERVE = 1024*1024

EXTRA_MIMES = {
    '.apk': 'application/vnd.android.package-archive',
    '.aab': 'application/x-authorware-bin',
    '.xapk': 'application/octet-stream',
    '.apkm': 'application/octet-stream',
    '.ipa': 'application/octet-stream',
    '.exe': 'application/vnd.microsoft.portable-executable',
    '.msi': 'application/x-msi',
    '.dmg': 'application/x-apple-diskimage',
    '.pkg': 'application/x-newton-compatible-pkg',
    '.deb': 'application/vnd.debian.binary-package',
    '.rpm': 'application/x-redhat-package-manager',
    '.appimage': 'application/x-executable',
    '.txt': 'text/plain; charset=utf-8',
    '.md': 'text/markdown; charset=utf-8',
    '.log': 'text/plain; charset=utf-8',
    '.json': 'application/json',
    '.csv': 'text/csv; charset=utf-8',
    '.pdf': 'application/pdf',
    '.zip': 'application/zip',
    '.7z': 'application/x-7z-compressed',
    '.rar': 'application/vnd.rar',
    '.mp3': 'audio/mpeg',
}

def guess_media_mime(filename):
    ext = Path(filename or '').suffix.lower()
    if ext in EXTRA_MIMES:
        return EXTRA_MIMES[ext]
    return (mimetypes.guess_type(filename or '')[0] or 'application/octet-stream')[:80]

def storage_ready():
    root=settings.STORAGE_ROOT.resolve()
    if not (root/settings.STORAGE_MARKER).is_file():
        raise OSError('Media drive unavailable. Run initstorage on the intended drive.')
    if settings.REQUIRE_MOUNT and not os.path.ismount(root):
        raise OSError('Expected media drive is not mounted.')
    return root

def path_for(key):
    root=storage_ready()
    p=(root/key).resolve()
    if not p.is_relative_to(root): raise Http404
    return p

def allowed(user):
    public=Q(public=True,status='ready',deleted__isnull=True,owner__is_active=True)
    if user.is_authenticated and user.is_active:
        shared_ids=MediaShare.objects.filter(recipient=user,enabled=True).values('media_id')
        shared=Q(pk__in=shared_ids,public=False,status='ready',deleted__isnull=True,owner__is_active=True,kind__in=['video','short'])
        return Media.objects.filter(public | Q(owner=user,deleted__isnull=True) | shared)
    return Media.objects.filter(public)

def usage(user):
    # Includes Trash and reserved capacity for not-yet-processed thumbnails.
    rows=Media.objects.filter(owner=user)
    actual=rows.aggregate(n=Sum('size'))['n'] or 0
    derived=rows.aggregate(n=Sum('derived_size'))['n'] or 0
    pending=rows.exclude(status='ready').count()*DERIVED_RESERVE
    reservations=Upload.objects.filter(owner=user)
    avatar=Avatar.objects.filter(user=user).first()
    return (avatar.size if avatar else 0)+actual+derived+pending+(reservations.aggregate(n=Sum('size'))['n'] or 0)+reservations.count()*DERIVED_RESERVE

def thumbnail_time(media):
    duration=media.duration
    if media.kind != 'video' or not math.isfinite(duration) or duration <= 0:
        return 0
    return 60 if duration > 60 else duration / 2


def video_thumbnail(media, source, target):
    # Render to a fresh file: a failed refresh must preserve the existing image.
    target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_name(target.stem+'-'+uuid.uuid4().hex+'.tmp.jpg')
    timestamp=thumbnail_time(media)
    try:
        for position in ([timestamp,0] if timestamp else [0]):
            temporary.unlink(missing_ok=True)
            subprocess.run(['ffmpeg','-protocol_whitelist','file,pipe','-nostdin','-v','error','-y','-ss',str(position),'-i',str(source),'-frames:v','1','-vf','scale=640:-2','-update','1',str(temporary)],capture_output=True,timeout=90,check=True)
            if temporary.is_file() and temporary.stat().st_size:
                if temporary.stat().st_size>DERIVED_RESERVE:
                    raise ValueError('Thumbnail exceeded storage allowance')
                temporary.replace(target)
                return
        raise ValueError('Could not extract a video thumbnail')
    finally:
        temporary.unlink(missing_ok=True)


def probe(media):
    from PIL import Image
    source=path_for(media.key)
    target=path_for(f'users/{media.owner_id}/derived/{media.id}.jpg')
    target.parent.mkdir(parents=True,exist_ok=True)
    if media.kind=='photo':
        with Image.open(source) as im:
            im.verify()
        with Image.open(source) as im:
            media.width,media.height=im.size
            media.mime=Image.MIME.get(im.format,'image/jpeg')
            if im.format not in ('JPEG','PNG','WEBP','GIF'): raise ValueError('Unsupported image format')
            im.thumbnail((640,640)); im.convert('RGB').save(target,'JPEG',quality=80)
    elif media.kind in ('app','file'):
        if not source.is_file():
            raise ValueError('Uploaded file is missing')
        media.mime=guess_media_mime(media.filename)
        media.duration=0;media.width=0;media.height=0
        if Path(media.filename).suffix.lower() in ('.jpg','.jpeg','.png','.webp','.gif'):
            try:
                with Image.open(source) as im:
                    im.verify()
                with Image.open(source) as im:
                    if im.format in ('JPEG','PNG','WEBP','GIF'):
                        media.width,media.height=im.size
                        im.thumbnail((640,640)); im.convert('RGB').save(target,'JPEG',quality=80)
            except Exception:
                target.unlink(missing_ok=True)
    else:
        result=subprocess.run(['ffprobe','-protocol_whitelist','file,pipe','-v','error','-show_format','-show_streams','-of','json',str(source)],capture_output=True,timeout=40,check=True)
        data=json.loads(result.stdout)
        streams=data.get('streams',[])
        # Album-cover streams do not turn audio into video.
        videos=[s for s in streams if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')]
        audio=[s for s in streams if s.get('codec_type')=='audio']
        if media.kind in ('video','short') and not videos: raise ValueError('No video stream found')
        if media.kind=='music' and (not audio or videos): raise ValueError('Choose Music only for audio files')
        media.duration=max(0,float(data.get('format',{}).get('duration',0)))
        media.mime=guess_media_mime(media.filename)
        if videos:
            media.width=videos[0].get('width',0);media.height=videos[0].get('height',0)
            from .video_prepare import prepare_video
            source=prepare_video(media, source, videos[0], audio)
            video_thumbnail(media, source, target)
    if target.exists():
        if target.stat().st_size>DERIVED_RESERVE: raise ValueError('Thumbnail exceeded storage allowance')
        media.thumb=str(target.relative_to(storage_ready()));media.derived_size=target.stat().st_size + (path_for(media.playback).stat().st_size if media.playback else 0)
    media.status='ready';media.error='';media.save(update_fields=['playback','status','error','thumb','derived_size','duration','width','height','mime'])
