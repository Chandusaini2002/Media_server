import hashlib, json, math, os, re, shutil, uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Q, F, Sum, Value, CharField, Case, When, IntegerField
from django.db.models.functions import Cast, Concat, MD5
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST, require_GET
from .forms import SignupForm
from .models import User, SiteSettings, Folder, Media, Upload, Favorite, Progress, Playlist, PlaylistItem, LoginAttempt, MediaShare, Message, Follow, MediaLike, MediaComment
from .services import allowed, usage, path_for, storage_ready, probe, guess_media_mime, DERIVED_RESERVE

EXTENSIONS={
    'video':{'.mp4','.webm','.mov','.mkv','.m4v'},
    'short':{'.mp4','.webm','.mov','.mkv','.m4v'},
    'music':{'.mp3','.m4a','.ogg','.wav','.flac','.aac'},
    'photo':{'.jpg','.jpeg','.png','.webp','.gif'},
    'app':{
        '.apk','.aab','.xapk','.apkm','.exe','.msi','.msix',
        '.dmg','.pkg','.deb','.rpm','.appimage','.flatpak',
        '.ipa','.jar','.zip','.7z','.tar','.gz','.xz','.bin','.run','.sh','.bat'
    },
    'file':{
        '.txt','.md','.pdf','.doc','.docx','.xls','.xlsx','.ppt','.pptx',
        '.csv','.tsv','.json','.xml','.yaml','.yml','.log','.ini','.cfg','.conf',
        '.rtf','.odt','.ods','.odp','.epub','.mobi',
        '.zip','.rar','.7z','.tar','.gz','.bz2','.xz','.iso',
        '.sql','.db','.sqlite3','.py','.js','.ts','.html','.css','.c','.cpp',
        '.java','.go','.rs','.php','.rb','.sh','.bat','.ps1',
        '.apk','.aab','.xapk','.exe','.msi','.dmg','.pkg','.deb','.rpm','.ipa','.jar','.bin',
        '.mp3','.m4a','.ogg','.wav','.flac','.aac',
        '.jpg','.jpeg','.png','.webp','.gif','.svg','.bmp',
        '.mp4','.webm','.mov','.mkv','.m4v'
    },
}

APP_INSTALLER_EXTS = {
    '.apk','.aab','.xapk','.apkm','.exe','.msi','.msix',
    '.dmg','.pkg','.deb','.rpm','.appimage','.flatpak','.ipa','.jar','.bin','.run'
}

def resolve_upload_kind(kind, filename):
    ext = Path(filename or '').suffix.lower()
    if kind == 'auto':
        if ext in EXTENSIONS['video']:
            return 'video'
        if ext in EXTENSIONS['music']:
            return 'music'
        if ext in EXTENSIONS['photo']:
            return 'photo'
        if ext in APP_INSTALLER_EXTS:
            return 'app'
        if not ext:
            raise ValueError('File must have an extension.')
        return 'file'
    if kind == 'file':
        if not ext:
            raise ValueError('File must have an extension.')
        return 'file'
    if kind not in EXTENSIONS or ext not in EXTENSIONS[kind]:
        raise ValueError('File extension does not match the selected media type.')
    return kind

def apply_search_query(items, q):
    if not q:
        return items
    q_filter = (
        Q(title__icontains=q) |
        Q(filename__icontains=q) |
        Q(description__icontains=q) |
        Q(kind__icontains=q) |
        Q(mime__icontains=q) |
        Q(owner__username__icontains=q)
    )
    q_low = q.lower().strip().lstrip('.')
    if q_low in ('image', 'images', 'photo', 'photos', 'pic', 'pictures'):
        q_filter |= Q(kind='photo')
    elif q_low in ('app', 'apps', 'apk', 'exe', 'dmg', 'deb', 'software', 'application', 'applications'):
        q_filter |= Q(kind='app')
    elif q_low in ('audio', 'mp3', 'song', 'songs', 'music', 'track', 'tracks'):
        q_filter |= Q(kind='music')
    elif q_low in ('short', 'shorts', 'reel', 'reels'):
        q_filter |= Q(kind='short')
    elif q_low in ('video', 'videos', 'movie', 'movies'):
        q_filter |= Q(kind='video')
    elif q_low in ('file', 'files', 'all files', 'doc', 'docs', 'document', 'documents', 'txt', 'text', 'pdf', 'zip'):
        q_filter |= Q(kind__in=['file', 'app'])
    return items.filter(q_filter)

def apply_category_tab(items, tab):
    tab = (tab or '').strip().lower()
    if not tab or tab == 'all':
        return items
    if tab in ('images', 'image', 'photo', 'photos'):
        return items.filter(Q(kind='photo') | Q(filename__iregex=r'\.(jpg|jpeg|png|webp|gif|bmp|svg)$'))
    if tab in ('short', 'shorts'):
        return items.filter(kind='short')
    if tab in ('video', 'videos'):
        return items.filter(kind='video')
    if tab in ('app', 'apps'):
        return items.filter(Q(kind='app') | Q(filename__iregex=r'\.(apk|aab|xapk|apkm|exe|msi|msix|dmg|pkg|deb|rpm|appimage|flatpak|ipa|jar)$'))
    if tab in ('mp3', 'music', 'audio'):
        return items.filter(Q(kind='music') | Q(filename__iregex=r'\.(mp3|m4a|ogg|wav|flac|aac)$'))
    if tab in ('txt', 'doc', 'docs', 'text'):
        return items.filter(
            Q(filename__iregex=r'\.(txt|md|pdf|doc|docx|xls|xlsx|ppt|pptx|csv|tsv|json|xml|yaml|yml|log|ini|cfg|conf|rtf|odt|epub)$') |
            (Q(kind='file') & ~Q(filename__iregex=r'\.(zip|rar|7z|tar|gz|bz2|xz|iso)$'))
        )
    if tab in ('files', 'file'):
        return items.annotate(
            file_priority=Case(
                When(kind__in=['file', 'app'], then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        ).order_by('file_priority', '-created', '-id')
    return items

def safe_name(value,limit=240):
    value=value.strip()
    if not value or len(value)>limit or any(c in value for c in '/\\') or any(ord(c)<32 for c in value) or value in ('.','..'):
        raise ValueError('Use a valid name without slashes or control characters.')
    return value

def config(): return SiteSettings.objects.get_or_create(pk=1)[0]

def auth_page(request, signup=False):
    if signup and not config().registration_open:
        return render(request,'auth.html',{'closed':True,'heading':'Registration is closed'})
    form=SignupForm(request.POST or None) if signup else AuthenticationForm(request,data=request.POST or None)
    if request.method=='POST':
        now=timezone.now()
        ip=request.META.get('REMOTE_ADDR','')
        if settings.USE_X_ACCEL and ip in ('127.0.0.1','::1'):ip=request.META.get('HTTP_X_REAL_IP',ip)
        keys=[hashlib.sha256(x.encode()).hexdigest() for x in ('ip:'+ip,'user:'+request.POST.get('username','').casefold())]
        with transaction.atomic():
            attempts=[]
            for key in keys:
                a,_=LoginAttempt.objects.get_or_create(key=key,defaults={'started':now})
                if now-a.started>timedelta(minutes=15): a.count=0;a.started=now
                attempts.append(a)
            if any(a.count>=15 for a in attempts):
                return render(request,'auth.html',{'form':form,'heading':'Try again in 15 minutes','signup':signup},status=429)
            for a in attempts: a.count+=1;a.save()
        if form.is_valid():
            try: user=form.save() if signup else form.get_user()
            except IntegrityError: form.add_error('username','This username is already taken.')
            else:
                login(request,user);LoginAttempt.objects.filter(key=keys[1]).delete()
                target=request.POST.get('next','')
                return redirect(target if url_has_allowed_host_and_scheme(target,{request.get_host()},require_https=request.is_secure()) else '/library/')
    return render(request,'auth.html',{'form':form,'heading':'Create your space' if signup else 'Welcome back','signup':signup,'next':request.GET.get('next',request.POST.get('next',''))})

@require_POST
def signout(request):
    logout(request);return redirect('/')

def public_media():
    return Media.objects.filter(public=True,status='ready',deleted__isnull=True,owner__is_active=True)

def shuffled(items, seed):
    return items.annotate(feed_order=MD5(Concat(Cast('id',CharField()),Value(seed)))).order_by('feed_order','id')

@require_GET
def search_suggestions(request):
    from .api import api_user
    user=api_user(request,allow_query=True)
    scope=request.GET.get('scope','public')
    if scope=='owner':
        if not user.is_authenticated:return JsonResponse({'error':'Login required'},status=401)
        items=Media.objects.filter(owner=user,deleted__isnull=True)
    elif scope=='public':items=public_media()
    else:return JsonResponse({'error':'Invalid search scope'},status=400)
    q=request.GET.get('q','').strip()[:200]
    if not q:return JsonResponse({'results':[]})
    kind=request.GET.get('kind')
    if kind in EXTENSIONS:items=items.filter(kind=kind)
    items=items.filter(Q(title__icontains=q)|Q(filename__icontains=q)|Q(description__icontains=q)).order_by('title','id')[:10]
    response=JsonResponse({'results':[{
        'title':m.title,
        'filename':m.filename,
        'kind':m.kind,
        'kind_display':m.get_kind_display(),
        'url':reverse('detail',args=[m.pk])+('?explore=1' if scope=='public' and m.kind=='video' else ''),
        'download_url':reverse('stream',args=[m.pk])+'?download=1',
    } for m in items]})
    response['Cache-Control']='private, no-store'
    return response

def confirm_password(request):
    now=timezone.now();key=hashlib.sha256(('destructive:'+str(request.user.pk)).encode()).hexdigest()
    attempt,_=LoginAttempt.objects.get_or_create(key=key,defaults={'started':now})
    if now-attempt.started>timedelta(minutes=15):attempt.count=0;attempt.started=now
    if attempt.count>=5:raise ValueError('Too many password attempts. Try again in 15 minutes.')
    if not request.user.check_password(request.POST.get('password','')):
        attempt.count+=1;attempt.save()
        raise ValueError('Incorrect password. No files were changed.')
    attempt.delete()

def browse(request, section='home', username=None):
    private_shorts=section=='short' and request.GET.get('visibility')=='private'
    personal=private_shorts or section in ('library','trash','favorites','history','playlists','photo')
    if personal and not request.user.is_authenticated:return redirect('/login/?next='+quote(request.get_full_path()))
    items=allowed(request.user)
    heading={
        'home':'Latest Media',
        'video':'Streamly Videos',
        'short':'Shorts',
        'music':'Tunely Music',
        'photo':'My photos',
        'images':'Images',
        'app':'Apps & Downloads',
        'file':'All Files & Documents',
        'library':'Your space. Your media.',
        'trash':'Trash',
        'favorites':'Favorites',
        'history':'Continue watching',
        'playlists':'Playlists',
    }.get(section,'Media')
    folders=None;current=None;playlist=None
    q=request.GET.get('q','').strip()[:200]
    tab=request.GET.get('tab','').strip().lower()
    has_explicit_seed='seed' in request.GET
    if section=='trash':items=Media.objects.filter(owner=request.user,deleted__isnull=False)
    elif section=='library':
        items=items.filter(owner=request.user)
        if request.GET.get('folder'):
            current=get_object_or_404(Folder,pk=request.GET['folder'],owner=request.user);items=items.filter(folder=current)
        folders=Folder.objects.filter(owner=request.user,parent=current).order_by('name')
    elif section=='favorites':items=items.filter(favorite__user=request.user)
    elif section=='history':items=items.filter(progress__user=request.user).order_by('-progress__updated')
    elif section=='playlists':
        if request.GET.get('playlist'):
            playlist=get_object_or_404(Playlist,pk=request.GET['playlist'],owner=request.user)
            items=items.filter(playlistitem__playlist=playlist).order_by('playlistitem__id')
        else:items=items.none()
    elif private_shorts:items=items.filter(kind='short',public=False,status='ready',owner__is_active=True)
    elif section=='short':items=public_media().filter(kind='short')
    elif section=='photo':items=items.filter(owner=request.user,kind='photo')
    else:
        if not has_explicit_seed and request.user.is_authenticated and request.user.is_active and not username:
            items=Media.objects.filter(
                Q(public=True,status='ready',deleted__isnull=True,owner__is_active=True) |
                Q(owner=request.user,status='ready',deleted__isnull=True)
            )
        else:
            items=public_media()
        if section in ('video','short','music','app'):items=items.filter(kind=section)
        elif section=='images':items=apply_category_tab(items,'images')
        elif section=='file':items=items.filter(kind__in=['file','app'])
    creator=None
    if username:
        creator=get_object_or_404(User,username__iexact=username,is_active=True)
        items=items.filter(owner=creator,public=True,status='ready');heading='@'+creator.username
    if q:
        items=apply_search_query(items,q)
    category_counts=None
    if section=='home':
        base_pool=items
        category_counts={
            'all':base_pool.count(),
            'images':apply_category_tab(base_pool,'images').count(),
            'short':apply_category_tab(base_pool,'short').count(),
            'video':apply_category_tab(base_pool,'video').count(),
            'app':apply_category_tab(base_pool,'app').count(),
            'mp3':apply_category_tab(base_pool,'mp3').count(),
            'txt':apply_category_tab(base_pool,'txt').count(),
            'files':base_pool.count(),
        }
        if tab:
            items=apply_category_tab(items,tab)
    elif tab:
        items=apply_category_tab(items,tab)
    if section=='library':
        if request.GET.get('visibility')=='private':items=items.filter(public=False)
        elif request.GET.get('visibility')=='public' or request.GET.get('published'):items=items.filter(public=True)
        if request.GET.get('kind') in EXTENSIONS:items=items.filter(kind=request.GET['kind'])
    feed_seed=request.GET.get('seed','')
    if not re.fullmatch(r'[a-f0-9]{32}',feed_seed):feed_seed=uuid.uuid4().hex
    if section=='short' and not username and not q and request.GET.get('sort','random')=='random':
        items=shuffled(items,feed_seed)
    elif section=='home' and not username and not q and not tab and (has_explicit_seed or request.GET.get('sort')=='random'):
        items=shuffled(items,feed_seed)
    elif request.GET.get('sort')=='title':
        items=items.order_by('title','id')
    elif tab not in ('files','file'):
        items=items.order_by('-created','-id')
    page=Paginator(items,12 if section=='short' else 24).get_page(request.GET.get('page'))
    used=usage(request.user) if request.user.is_authenticated else 0
    context={
        'private_shorts':private_shorts,
        'search_scope':'owner' if personal else 'public',
        'search_action':'/library/' if personal else ('/' if section=='home' else request.path),
        'feed_seed':feed_seed,
        'public_browse':not personal,
        'page':page,
        'section':section,
        'tab':tab or 'all',
        'category_counts':category_counts,
        'heading':heading,
        'folders':folders,
        'current':current,
        'q':q,
        'creator':creator,
        'used':used,
        'percent':min(100,round(100*used/max(1,request.user.quota))) if request.user.is_authenticated else 0,
        'playlist':playlist,
    }
    if request.user.is_authenticated:
        context['all_folders']=Folder.objects.filter(owner=request.user).order_by('name')
        context['playlists']=Playlist.objects.filter(owner=request.user)
    if section=='music':
        liked_pks = set(MediaLike.objects.filter(user=request.user).values_list('media_id', flat=True)) if request.user.is_authenticated else set()
        server_tracks=[]
        for idx,m in enumerate(items.select_related('owner')[:100]):
            server_tracks.append({
                'id':f'server-{m.pk}',
                'pk':str(m.pk),
                'title':m.title,
                'artist':f'@{m.owner.username}',
                'genre':'Uploaded',
                'src':reverse('stream',args=[m.pk]),
                'download_url':reverse('stream',args=[m.pk])+'?download=1',
                'detail_url':reverse('detail',args=[m.pk]),
                'thumb':reverse('thumb',args=[m.pk]) if (m.thumb and not m.deleted) else '',
                'hue':(idx*47+190)%360,
                'duration':m.duration or 0,
                'likes':m.likes.count(),
                'liked':m.pk in liked_pks,
            })
        context['server_tracks_json']=json.dumps(server_tracks)
        return render(request,'music.html',context)
    if section=='video':
        liked_pks = set(MediaLike.objects.filter(user=request.user).values_list('media_id', flat=True)) if request.user.is_authenticated else set()
        followed_ids = set(Follow.objects.filter(user=request.user).values_list('creator_id', flat=True)) if request.user.is_authenticated else set()
        progress_map = (
            {
                row.media_id: (float(row.seconds or 0.0), int(row.updated.timestamp() * 1000) if row.updated else 0)
                for row in Progress.objects.filter(user=request.user)
            }
            if request.user.is_authenticated else {}
        )
        server_videos=[]
        for idx,m in enumerate(items.select_related('owner')[:100]):
            prog_sec, prog_updated = progress_map.get(m.pk, (0.0, 0))
            real_comments = [
                {
                    'user': f'@{c.user.username}',
                    'time': c.created.strftime('%b %d, %H:%M'),
                    'text': c.body,
                }
                for c in m.comments.select_related('user')[:100]
            ]
            server_videos.append({
                'pk':str(m.pk),
                'title':m.title,
                'channel':f'@{m.owner.username}',
                'cat':'Uploaded',
                'views':m.views_count,
                'likes':m.likes.count(),
                'liked':m.pk in liked_pks,
                'subs':Follow.objects.filter(creator=m.owner).count(),
                'subscribed':m.owner_id in followed_ids,
                'comments':real_comments,
                'age':m.created.strftime('%b %d, %Y') if m.created else 'Recently added',
                'dur':round(m.duration) if m.duration else 0,
                'position':prog_sec,
                'position_updated':prog_updated,
                'hue':(idx*43+160)%360,
                'src':reverse('stream',args=[m.pk]),
                'download_url':reverse('stream',args=[m.pk])+'?download=1',
                'thumb':reverse('thumb',args=[m.pk]) if (m.thumb and not m.deleted) else '',
                'desc':m.description or f'{m.filename} · Uploaded by @{m.owner.username}',
            })
        context['server_videos_json']=json.dumps(server_videos)
        return render(request,'videos.html',context)
    if section=='short':
        liked_pks = set(MediaLike.objects.filter(user=request.user).values_list('media_id', flat=True)) if request.user.is_authenticated else set()
        followed_ids = set(Follow.objects.filter(user=request.user).values_list('creator_id', flat=True)) if request.user.is_authenticated else set()
        server_shorts=[]
        for idx,m in enumerate(page.object_list):
            real_comments = [
                {
                    'u': c.user.username,
                    't': c.body,
                    'w': c.created.strftime('%b %d, %H:%M'),
                }
                for c in m.comments.select_related('user')[:100]
            ]
            server_shorts.append({
                'id':str(m.pk),
                'pk':str(m.pk),
                'title':m.title,
                'user':m.owner.username,
                'cap':f'{m.title} — {m.description}' if m.description else m.title,
                'src':reverse('stream',args=[m.pk]),
                'download_url':reverse('stream',args=[m.pk])+'?download=1',
                'dur':round(m.duration) if m.duration else 10,
                'views':m.views_count,
                'likes':m.likes.count(),
                'liked':m.pk in liked_pks,
                'followed':m.owner_id in followed_ids,
                'cCount':len(real_comments),
                'comments':real_comments,
                'color':['#ff3b6b','#e2733b','#3b8bff','#1fa6a0','#b13bff'][idx%5],
            })
        context['server_shorts_json']=json.dumps(server_shorts)
        return render(request,'shorts.html',context)
    if section in ('photo','images'):
        server_photos=[]
        for idx,m in enumerate(items.select_related('owner')[:100]):
            server_photos.append({
                'id':str(m.pk),
                'title':m.title,
                'filename':m.filename,
                'owner':f'@{m.owner.username}',
                'src':reverse('stream',args=[m.pk]),
                'download_url':reverse('stream',args=[m.pk])+'?download=1',
                'size_label':f'{max(1, round((m.size or 1048576)/1024))} KB',
            })
        context['server_photos_json']=json.dumps(server_photos)
        return render(request,'photos.html',context)
    if section=='app':
        server_apps=[]
        for idx,m in enumerate(items.select_related('owner')[:100]):
            server_apps.append({
                'id':str(m.pk),
                'title':m.title,
                'filename':m.filename,
                'ext':m.ext_badge,
                'owner':f'@{m.owner.username}',
                'size_mb':max(1, round((m.size or 15728640)/(1024*1024), 1)),
                'desc':m.description,
                'download_url':reverse('stream',args=[m.pk])+'?download=1',
            })
        context['server_apps_json']=json.dumps(server_apps)
        return render(request,'apps.html',context)
    return render(request,'browse.html',context)

def detail(request,pk):
    item=get_object_or_404(allowed(request.user),pk=pk)
    progress=Progress.objects.filter(user=request.user,media=item).first() if request.user.is_authenticated else None
    explore=request.GET.get('explore')=='1' and item.public and item.kind=='video'
    recommendation_pool=public_media() if item.public else allowed(request.user).filter(public=False,status='ready',owner__is_active=True)
    recommendations=list(recommendation_pool.filter(kind='video').exclude(pk=item.pk).order_by('?')[:10]) if item.kind=='video' else []
    next_item=recommendations[0] if explore and recommendations else None
    text_preview=None
    if item.status=='ready' and not item.deleted and item.is_text_file:
        try:
            p=path_for(item.key)
            if p.is_file():
                with open(p,'rb') as f:
                    text_preview=f.read(65536).decode('utf-8',errors='replace')
        except OSError:
            text_preview=None
    return render(request,'detail.html',{
        'recommendations':recommendations,
        'next_item':next_item,
        'explore':explore,
        'text_preview':text_preview,
        'search_scope':'owner' if item.owner_id==request.user.pk and not explore else 'public',
        'search_action':'/library/' if item.owner_id==request.user.pk and not explore else '/',
        'item':item,
        'position':progress.seconds if progress else 0,
        'position_updated':int(progress.updated.timestamp()*1000) if (progress and progress.updated) else 0,
        'playlists':Playlist.objects.filter(owner=request.user) if request.user.is_authenticated else [],
        'all_folders':Folder.objects.filter(owner=request.user).order_by('name') if request.user.is_authenticated else [],
    })

@login_required
def upload_page(request):
    kind = request.GET.get('kind', 'auto')
    if kind not in ('auto','app','file','video','short','music','photo'): kind = 'auto'
    return render(request,'upload.html',{'folders':Folder.objects.filter(owner=request.user),'max_file':settings.MAX_FILE_BYTES,'selected_kind':kind})

@login_required
@require_POST
def upload_start(request):
    try:
        root=storage_ready();data=json.loads(request.body)
        name=safe_name(data.get('name',''));size=int(data.get('size',0));kind=resolve_upload_kind(data.get('kind'),name)
        if size<=0 or size>settings.MAX_FILE_BYTES:raise ValueError('File exceeds the allowed size or is empty.')
        folder=get_object_or_404(Folder,pk=data['folder'],owner=request.user) if data.get('folder') else None
        with transaction.atomic():
            if Upload.objects.count()>=settings.UPLOAD_LIMIT or Upload.objects.filter(owner=request.user).count()>=2:
                return JsonResponse({'error':'Upload slots are busy. Waiting…'},status=429)
            if usage(request.user)+size+DERIVED_RESERVE>request.user.quota:raise ValueError('Not enough account storage.')
            reserved=sum(Upload.objects.values_list('size',flat=True))
            if shutil.disk_usage(root).free<reserved+size+64*1024**2:raise ValueError('Not enough free disk space.')
            u=Upload.objects.create(owner=request.user,folder=folder,filename=name,size=size,kind=kind)
        return JsonResponse({'id':str(u.id),'chunk_size':settings.CHUNK_BYTES,'kind':kind})
    except (ValueError,TypeError,KeyError) as e:return JsonResponse({'error':str(e)},status=400)
    except OSError as e:return JsonResponse({'error':str(e)},status=503)

@login_required
@require_POST
def upload_chunk(request,pk):
    try:
        if int(request.META.get('CONTENT_LENGTH') or 0)>settings.CHUNK_BYTES:return JsonResponse({'error':'Chunk too large'},status=413)
        payload=request.body
        if not payload or len(payload)>settings.CHUNK_BYTES:return JsonResponse({'error':'Invalid chunk size'},status=400)
        offset=int(request.GET.get('offset','-1'))
        with transaction.atomic():
            u=get_object_or_404(Upload,pk=pk,owner=request.user)
            if offset!=u.offset:return JsonResponse({'error':'Offset mismatch','offset':u.offset},status=409)
            if u.offset+len(payload)>u.size:return JsonResponse({'error':'Upload exceeds reserved size'},status=400)
            p=path_for(f'tmp/{u.id}.part');p.parent.mkdir(exist_ok=True)
            with open(p,'r+b' if p.exists() else 'wb') as f:
                f.seek(u.offset);f.write(payload);f.truncate();f.flush();os.fsync(f.fileno())
            u.offset+=len(payload);u.save()
        return JsonResponse({'offset':u.offset})
    except ValueError:return JsonResponse({'error':'Invalid offset'},status=400)
    except OSError:return JsonResponse({'error':'Storage unavailable or full'},status=503)

@login_required
@require_POST
def upload_finish(request,pk):
    existing=Media.objects.filter(pk=pk,owner=request.user).first()
    if existing:return JsonResponse({'url':reverse('detail',args=[existing.id]),'id':str(existing.id)})
    want_public=False
    if request.body:
        try:want_public=bool(json.loads(request.body.decode('utf-8') or '{}').get('public'))
        except Exception:want_public=False
    try:
        with transaction.atomic():
            u=get_object_or_404(Upload,pk=pk,owner=request.user)
            if u.offset!=u.size:return JsonResponse({'error':'Upload is incomplete'},status=400)
            source=path_for(f'tmp/{u.id}.part')
            if not source.is_file() or source.stat().st_size!=u.size:return JsonResponse({'error':'Upload data missing'},status=400)
            key=f'users/{request.user.pk}/originals/{u.id}{Path(u.filename).suffix.lower()}'
            target=path_for(key);target.parent.mkdir(parents=True,exist_ok=True)
            if target.exists():target.unlink()
            os.link(source,target)
            m=Media.objects.create(
                id=u.id,owner=request.user,folder=u.folder,filename=u.filename,
                title=Path(u.filename).stem[:200],kind=u.kind,size=u.size,key=key,
                mime=guess_media_mime(u.filename),public=want_public
            )
            u.delete();transaction.on_commit(lambda:source.unlink(missing_ok=True))
        if m.kind in ('app','file') or (m.kind=='photo' and want_public):
            try:probe(m)
            except Exception as e:
                m.status='failed';m.public=False;m.error=str(e)[:500];m.save(update_fields=['status','public','error'])
        return JsonResponse({'url':reverse('detail',args=[m.id]),'id':str(m.id),'status':m.status,'public':m.public})
    except OSError:return JsonResponse({'error':'Storage unavailable or full'},status=503)

@login_required
@require_POST
def upload_cancel(request,pk):
    try:
        with transaction.atomic():
            u=get_object_or_404(Upload,pk=pk,owner=request.user)
            path_for(f'tmp/{u.id}.part').unlink(missing_ok=True);u.delete()
        return JsonResponse({'ok':True})
    except OSError:return JsonResponse({'error':'Storage unavailable'},status=503)

@login_required
@require_POST
def media_action(request,pk):
    with transaction.atomic():
        m=get_object_or_404(Media,pk=pk,owner=request.user);action=request.POST.get('action')
        try:
            if action in ('trash','delete'):confirm_password(request)
            if action=='rename':
                name=safe_name(request.POST.get('name',''))
                if Path(name).suffix.lower()!=Path(m.filename).suffix.lower():raise ValueError('Keep the original file extension.')
                m.filename=name
            elif action=='edit':m.title=safe_name(request.POST.get('title',''),200);m.description=request.POST.get('description','')[:3000]
            elif action=='publish':
                if m.status!='ready' or m.deleted:raise ValueError('Only ready files can be published.')
                m.public=True
            elif action=='unpublish':m.public=False
            elif action=='trash':
                m.deleted=timezone.now();m.public=False;m.shares.update(enabled=False)
            elif action=='restore':m.deleted=None;m.public=False
            elif action=='move':m.folder=get_object_or_404(Folder,pk=request.POST['folder'],owner=request.user) if request.POST.get('folder') else None
            elif action=='retry':
                if m.status!='failed':raise ValueError('Only failed files can be retried.')
                m.status='queued';m.error='';m.attempts=0
            elif action=='delete':
                if not m.deleted:raise ValueError('Move this file to Trash first.')
                if m.status=='processing':raise ValueError('Wait for processing before permanently deleting.')
                path_for(m.key).unlink(missing_ok=True)
                if m.thumb:path_for(m.thumb).unlink(missing_ok=True)
                if m.playback:path_for(m.playback).unlink(missing_ok=True)
                m.delete();messages.success(request,'File permanently deleted.');return redirect('/settings/#trash' if request.POST.get('return_to')=='settings-trash' else '/trash/')
            else:raise ValueError('Unknown action')
            m.save();messages.success(request,'Changes saved.')
        except (ValueError,OSError) as e:messages.error(request,str(e))
    if action in ('delete','restore'):
        return redirect('/settings/#trash' if request.POST.get('return_to')=='settings-trash' else '/trash/')
    return redirect('/library/')

@login_required
@require_POST
def folder_action(request):
    try:
        with transaction.atomic():
            action=request.POST.get('action','create')
            f=get_object_or_404(Folder,pk=request.POST['id'],owner=request.user) if action!='create' else Folder(owner=request.user)
            if action=='delete':
                if Folder.objects.filter(parent=f).exists() or Media.objects.filter(folder=f).exists() or Upload.objects.filter(folder=f).exists():raise ValueError('Folder must be empty before deletion.')
                f.delete()
            else:
                if action in ('create','rename'):f.name=safe_name(request.POST.get('name',''),120)
                if action in ('create','move'):
                    parent=get_object_or_404(Folder,pk=request.POST['parent'],owner=request.user) if request.POST.get('parent') else None
                    cursor=parent
                    while cursor:
                        if cursor.pk==f.pk:raise ValueError('A folder cannot be moved inside itself.')
                        cursor=cursor.parent
                    f.parent=parent
                f.save()
        messages.success(request,'Folder updated.')
    except ValueError as e:messages.error(request,str(e))
    return redirect('/library/')

@login_required
@require_POST
def favorite(request,pk):
    m=get_object_or_404(allowed(request.user),pk=pk);obj,new=Favorite.objects.get_or_create(user=request.user,media=m)
    if not new:obj.delete()
    return JsonResponse({'saved':new})

@login_required
@require_POST
def progress(request,pk):
    m=get_object_or_404(allowed(request.user),pk=pk,status='ready')
    try:
        seconds=float(json.loads(request.body).get('seconds',0))
        if not math.isfinite(seconds) or seconds<0:raise ValueError
        seconds=min(seconds,m.duration) if m.duration else seconds
    except (ValueError,TypeError):return JsonResponse({'error':'Invalid position'},status=400)
    Progress.objects.update_or_create(user=request.user,media=m,defaults={'seconds':seconds})
    return JsonResponse({'ok':True})

@login_required
@require_POST
def playlist_action(request):
    action=request.POST.get('action')
    if action=='create':
        try:Playlist.objects.create(owner=request.user,name=safe_name(request.POST.get('name',''),100))
        except ValueError as e:messages.error(request,str(e))
    else:
        p=get_object_or_404(Playlist,pk=request.POST.get('playlist'),owner=request.user)
        if action=='delete':p.delete()
        elif action=='add':
            m=get_object_or_404(allowed(request.user),pk=request.POST.get('media'));PlaylistItem.objects.get_or_create(playlist=p,media=m)
        elif action=='remove':PlaylistItem.objects.filter(playlist=p,media_id=request.POST.get('media')).delete()
    return redirect('/playlists/')

@login_required
def profile(request):
    password_form=PasswordChangeForm(request.user,request.POST if request.POST.get('action')=='password' else None)
    if request.method=='POST':
        if request.POST.get('action')=='password':
            if password_form.is_valid():
                user=password_form.save();update_session_auth_hash(request,user);messages.success(request,'Password changed.');return redirect('/settings/')
        else:
            name=request.POST.get('username','').strip()
            try:
                request.user._meta.get_field('username').run_validators(name)
                if not name:raise ValueError('Username is required.')
                if User.objects.filter(username__iexact=name).exclude(pk=request.user.pk).exists():raise ValueError('Username is taken.')
                request.user.username=name;request.user.bio=request.POST.get('bio','')[:300]
                with transaction.atomic():request.user.save()
                messages.success(request,'Profile updated.');return redirect('/settings/')
            except Exception as e:
                from django.core.exceptions import ValidationError
                if not isinstance(e,(ValidationError,ValueError,IntegrityError)):raise
                messages.error(request,'Invalid or unavailable username.')
    trash_qs=Media.objects.filter(owner=request.user,deleted__isnull=False).order_by('-deleted','-id')
    trash_days=SiteSettings.objects.values_list('trash_days',flat=True).first() or 30
    accessible=allowed(request.user)
    favorites_qs=accessible.filter(favorite__user=request.user).select_related('owner').order_by('-created','-id')
    favorites_items=list(favorites_qs[:50])
    history_qs=Progress.objects.filter(user=request.user,media__in=accessible).select_related('media','media__owner').order_by('-updated','-id')
    return render(request,'settings.html',{
        'password_form':password_form,
        'used':usage(request.user),
        'server_hw':_read_server_hardware(),
        'trash_items':list(trash_qs[:50]),
        'trash_count':trash_qs.count(),
        'trash_size':trash_qs.aggregate(total=Sum('size'))['total'] or 0,
        'trash_days':trash_days,
        'favorites_items':favorites_items,
        'favorites_count':favorites_qs.count(),
        'favorite_ids_json':json.dumps([str(m.pk) for m in favorites_items]),
        'history_items':list(history_qs[:50]),
        'history_count':history_qs.count(),
    })

@require_GET
def stream(request,pk,asset='original'):
    from .api import api_user
    user=api_user(request,allow_query=True)
    m=get_object_or_404(allowed(user),pk=pk,status='ready')
    use_playback=asset!='thumb' and not request.GET.get('download') and bool(m.playback)
    key=m.thumb if asset=='thumb' else (m.playback if use_playback else m.key)
    if not key:raise Http404
    try:p=path_for(key)
    except OSError:return HttpResponse('Media drive unavailable',status=503)
    if not p.is_file():raise Http404
    mime='image/jpeg' if asset=='thumb' else ('video/mp4' if use_playback else m.mime)
    if settings.USE_X_ACCEL:
        response=HttpResponse(content_type=mime);response['X-Accel-Redirect']='/_protected/'+quote(key)
    else:
        size=p.stat().st_size;start=0;end=size-1;status=200
        byte_range=request.headers.get('Range')
        if byte_range:
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',byte_range)
            if not match or not any(match.groups()):
                response=HttpResponse(status=416);response['Content-Range']=f'bytes */{size}';return response
            a,b=match.groups()
            if a:start=int(a);end=min(int(b),end) if b else end
            else:start=max(0,size-int(b))
            if start>end or start>=size or (not a and b=='0'):
                response=HttpResponse(status=416);response['Content-Range']=f'bytes */{size}';return response
            status=206
        def chunks():
            with open(p,'rb') as f:
                f.seek(start);remaining=end-start+1
                while remaining>0:
                    block=f.read(min(64*1024,remaining))
                    if not block:break
                    remaining-=len(block);yield block
        response=StreamingHttpResponse(chunks(),status=status,content_type=mime)
        response['Content-Length']=str(end-start+1)
        if status==206:response['Content-Range']=f'bytes {start}-{end}/{size}'
    response['Accept-Ranges']='bytes';response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff'
    if request.GET.get('download')=='1':
        ascii_name=re.sub(r'[^\x20-\x7e]','_',m.filename).replace('"','_')
        response['Content-Disposition']=f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(m.filename)}'
    return response

@login_required
@require_POST
def avatar_upload(request):
    import io, uuid
    from PIL import Image, ImageOps, UnidentifiedImageError
    from .models import Avatar
    try:
        uploaded=request.FILES.get('avatar')
        if not uploaded or uploaded.size>2*1024**2:raise ValueError('Choose an image smaller than 2 MB.')
        with Image.open(uploaded) as im:
            if im.width*im.height>20_000_000:raise ValueError('Image dimensions are too large.')
            im=ImageOps.fit(ImageOps.exif_transpose(im).convert('RGB'),(256,256))
            out=io.BytesIO();im.save(out,'JPEG',quality=85);data=out.getvalue()
        key=f'users/{request.user.pk}/avatar/{uuid.uuid4()}.jpg'
        with transaction.atomic():
            old=Avatar.objects.filter(user=request.user).first()
            if usage(request.user)+len(data)-(old.size if old else 0)>request.user.quota:raise ValueError('Not enough account storage.')
            p=path_for(key);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
            Avatar.objects.update_or_create(user=request.user,defaults={'key':key,'size':len(data)})
            if old:transaction.on_commit(lambda:path_for(old.key).unlink(missing_ok=True))
        messages.success(request,'Public profile avatar updated.')
    except (ValueError,OSError,UnidentifiedImageError) as e:messages.error(request,str(e))
    return redirect('/settings/')

@require_GET
def avatar_file(request,username):
    from .models import Avatar
    from django.http import FileResponse
    avatar=get_object_or_404(Avatar,user__username__iexact=username,user__is_active=True)
    try:p=path_for(avatar.key)
    except OSError:return HttpResponse(status=503)
    if not p.is_file():raise Http404
    r=FileResponse(open(p,'rb'),content_type='image/jpeg');r['Cache-Control']='private, no-store';return r

@login_required
@require_GET
def media_status(request,pk):
    m=get_object_or_404(Media,pk=pk,owner=request.user)
    return JsonResponse({'status':m.status,'error':m.error,'public':m.public})


@login_required
@require_GET
def private_shared(request):
    owned = MediaShare.objects.filter(media__owner=request.user, media__deleted__isnull=True).select_related('media', 'recipient').order_by('-updated', '-pk')
    received = allowed(request.user).filter(public=False, status='ready', shares__recipient=request.user, shares__enabled=True).exclude(owner=request.user).distinct()
    selected = None
    if request.GET.get('media'):
        selected = get_object_or_404(Media, pk=request.GET['media'], owner=request.user, deleted__isnull=True, kind__in=['video','short'])
    return render(request, 'private_shared.html', {
        'owned_shares': Paginator(owned, 25).get_page(request.GET.get('page')),
        'received': Paginator(received, 24).get_page(request.GET.get('received_page')),
        'selected': selected,
        'search_scope': 'owner', 'search_action': '/library/',
    })

@login_required
@require_POST
def share_action(request, pk):
    with transaction.atomic():
        media = get_object_or_404(Media.objects.select_for_update(), pk=pk, owner=request.user, deleted__isnull=True, kind__in=['video','short'])
        action = request.POST.get('action')
        if action not in ('grant', 'access', 'deny'):
            return HttpResponse('Unknown sharing action', status=400)
        if action != 'deny' and (media.public or media.status != 'ready'):
            messages.error(request, 'Only ready, private videos and Shorts can be shared. Make this file private first.')
            return redirect('/library/shared/?media='+str(media.pk))
        if action == 'grant':
            username = request.POST.get('username','').strip()
            recipient = User.objects.filter(username__iexact=username, is_active=True).first()
            if not recipient or recipient.pk == request.user.pk:
                messages.error(request, 'Enter the exact username of another active account.')
            else:
                MediaShare.objects.update_or_create(media=media, recipient=recipient, defaults={'enabled':True})
                messages.success(request, 'Private access granted to @'+recipient.username+'.')
        else:
            share = get_object_or_404(MediaShare, pk=request.POST.get('share'), media=media)
            if action == 'access' and not share.recipient.is_active:
                messages.error(request, 'This account is inactive.')
            else:
                share.enabled = action == 'access'
                share.save(update_fields=['enabled','updated'])
                messages.success(request, 'Access allowed.' if share.enabled else 'Private access denied.')
    return redirect('/library/shared/?media='+str(media.pk))


@login_required
def messages_page(request):
    other_username = request.GET.get('u', '').strip()
    active_user = None
    if other_username:
        active_user = User.objects.filter(username__iexact=other_username, is_active=True).exclude(pk=request.user.pk).first()

    if request.method == 'POST':
        recipient_name = request.POST.get('recipient', '').strip()
        body = request.POST.get('body', '').strip()
        recipient = User.objects.filter(username__iexact=recipient_name, is_active=True).exclude(pk=request.user.pk).first()
        if recipient and body:
            Message, Follow, MediaLike, MediaComment.objects.create(sender=request.user, recipient=recipient, body=body)
            messages.success(request, f'Message, Follow, MediaLike, MediaComment sent to @{recipient.username}.')
            return redirect(f'/messages/?u={recipient.username}')
        else:
            messages.error(request, 'Recipient not found or message is empty.')

    followed_ids = Follow.objects.filter(user=request.user).values_list('creator_id', flat=True) if request.user.is_authenticated else []
    users = list(User.objects.filter(id__in=followed_ids, is_active=True).order_by('username'))
    if not active_user and users:
        active_user = users[0]

    chat_messages = []
    if active_user:
        chat_messages = Message, Follow, MediaLike, MediaComment.objects.filter(
            Q(sender=request.user, recipient=active_user) |
            Q(sender=active_user, recipient=request.user)
        ).order_by('created')
        Message, Follow, MediaLike, MediaComment.objects.filter(sender=active_user, recipient=request.user, read=False).update(read=True)

    return render(request, 'messages.html', {
        'users': users,
        'active_user': active_user,
        'chat_messages': chat_messages,
        'heading': 'Message, Follow, MediaLike, MediaComments',
        'search_scope': 'owner',
        'search_action': '/library/',
    })

@login_required
def toggle_follow(request, username):
    creator = get_object_or_404(User, username__iexact=username, is_active=True)
    if creator == request.user:
        return JsonResponse({'error': 'Cannot follow yourself'}, status=400)
    source = request.POST.get('source', 'reels')
    obj = Follow.objects.filter(user=request.user, creator=creator).first()
    if obj:
        obj.delete()
        following = False
    else:
        Follow.objects.create(user=request.user, creator=creator, source=source)
        following = True
    return JsonResponse({'following': following, 'username': creator.username, 'followers': Follow.objects.filter(creator=creator).count()})


@require_POST
def media_view_hit(request, pk):
    item = get_object_or_404(allowed(request.user), pk=pk)
    Media.objects.filter(pk=item.pk).update(views_count=F('views_count') + 1)
    item.refresh_from_db(fields=['views_count'])
    return JsonResponse({'views': item.views_count})


@login_required
@require_POST
def media_like_toggle(request, pk):
    item = get_object_or_404(allowed(request.user), pk=pk)
    existing = MediaLike.objects.filter(user=request.user, media=item).first()
    if existing:
        existing.delete()
        liked = False
    else:
        MediaLike.objects.create(user=request.user, media=item)
        liked = True
    return JsonResponse({'liked': liked, 'likes': item.likes.count()})


@login_required
@require_POST
def media_comment_create(request, pk):
    item = get_object_or_404(allowed(request.user), pk=pk)
    try:
        data = json.loads(request.body or '{}')
        body = str(data.get('body', '')).strip()[:2000]
    except Exception:
        body = request.POST.get('body', '').strip()[:2000]
    if not body:
        return JsonResponse({'error': 'Comment cannot be empty'}, status=400)
    c = MediaComment.objects.create(user=request.user, media=item, body=body)
    return JsonResponse({
        'user': f'@{request.user.username}',
        'username': request.user.username,
        'time': c.created.strftime('%b %d, %H:%M'),
        'text': c.body,
        'count': item.comments.count(),
    })


_SYS_PREV = {'ts': 0.0, 'cpu': None, 'net': None}

def _read_cpu_times():
    try:
        with open('/proc/stat', 'r', encoding='utf-8') as f:
            parts = f.readline().split()[1:]
        nums = [int(x) for x in parts[:8]]
        idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
        total = sum(nums)
        return idle, total
    except Exception:
        return None

def _read_net_bytes():
    rx = 0
    tx = 0
    ifaces = []
    try:
        with open('/proc/net/dev', 'r', encoding='utf-8') as f:
            for line in f.readlines()[2:]:
                if ':' not in line:
                    continue
                name, data = line.split(':', 1)
                name = name.strip()
                if name == 'lo':
                    continue
                cols = data.split()
                if len(cols) >= 9:
                    r_b = int(cols[0])
                    t_b = int(cols[8])
                    rx += r_b
                    tx += t_b
                    if r_b > 0 or t_b > 0:
                        ifaces.append(name)
    except Exception:
        pass
    return rx, tx, ifaces

def _systemctl_state(unit):
    import subprocess
    try:
        r = subprocess.run(['systemctl', 'is-active', unit], capture_output=True, text=True, timeout=3)
        out = (r.stdout or '').strip()
        return out if out else 'inactive'
    except Exception:
        return 'unknown'

def _detect_service_state(candidates):
    for name in candidates:
        st = _systemctl_state(name)
        if st in ('active', 'activating', 'reloading', 'failed'):
            return {'unit': name, 'status': st}
    return {'unit': candidates[0], 'status': _systemctl_state(candidates[0])}

def _hotspot_summary():
    import subprocess
    info = {'status': 'unknown', 'driver': 'none', 'interface': '', 'ip': '', 'connected_clients': 0}
    # Read-only detection: never modifies or reads secrets/passwords
    hostapd_st = _systemctl_state('hostapd')
    if hostapd_st == 'active':
        info['status'] = 'active'
        info['driver'] = 'hostapd'
    else:
        try:
            r = subprocess.run(['nmcli', '-t', '-f', 'TYPE,DEVICE,STATE', 'device', 'status'], capture_output=True, text=True, timeout=3)
            for line in (r.stdout or '').splitlines():
                parts = line.split(':')
                if len(parts) >= 3 and parts[0] == 'wifi' and parts[2] == 'connected':
                    info['interface'] = parts[1]
                    info['status'] = 'active'
                    info['driver'] = 'NetworkManager'
                    break
        except Exception:
            pass
    if not info['interface']:
        try:
            r = subprocess.run(['ip', '-o', '-4', 'addr', 'show'], capture_output=True, text=True, timeout=3)
            for line in (r.stdout or '').splitlines():
                cols = line.split()
                if len(cols) >= 4 and cols[1].startswith(('wl', 'ap', 'uap')):
                    info['interface'] = cols[1]
                    info['ip'] = cols[3].split('/')[0]
                    if info['status'] == 'unknown':
                        info['status'] = 'active'
                    break
        except Exception:
            pass
    elif not info['ip']:
        try:
            r = subprocess.run(['ip', '-o', '-4', 'addr', 'show', 'dev', info['interface']], capture_output=True, text=True, timeout=3)
            for line in (r.stdout or '').splitlines():
                cols = line.split()
                if len(cols) >= 4:
                    info['ip'] = cols[3].split('/')[0]
                    break
        except Exception:
            pass
    if info['interface']:
        try:
            r = subprocess.run(['iw', 'dev', info['interface'], 'station', 'dump'], capture_output=True, text=True, timeout=3)
            if r.returncode == 0:
                info['connected_clients'] = sum(1 for ln in (r.stdout or '').splitlines() if ln.startswith('Station '))
            else:
                r2 = subprocess.run(['ip', 'neigh', 'show', 'dev', info['interface']], capture_output=True, text=True, timeout=3)
                info['connected_clients'] = sum(1 for ln in (r2.stdout or '').splitlines() if 'REACHABLE' in ln or 'STALE' in ln or 'DELAY' in ln)
        except Exception:
            pass
    return info

def _read_server_hardware():
    import platform, subprocess, time as _time
    now = _time.monotonic()
    cores = os.cpu_count() or 1
    try:
        load1, load5, load15 = [round(x, 2) for x in os.getloadavg()]
    except Exception:
        load1 = load5 = load15 = 0.0

    cpu_pct = 0.0
    cur_cpu = _read_cpu_times()
    if cur_cpu:
        prev_cpu = _SYS_PREV.get('hw_cpu')
        if not prev_cpu or (now - _SYS_PREV.get('hw_ts', 0)) > 15:
            _time.sleep(0.1)
            prev_cpu = cur_cpu
            cur_cpu = _read_cpu_times() or cur_cpu
        d_idle = cur_cpu[0] - prev_cpu[0]
        d_total = cur_cpu[1] - prev_cpu[1]
        if d_total > 0:
            cpu_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - d_idle / d_total))), 1)
        _SYS_PREV['hw_cpu'] = cur_cpu
        _SYS_PREV['hw_ts'] = now
    else:
        # Cross-platform fallback for macOS CPU utilization from load average.
        cpu_pct = round(max(0.0, min(100.0, (load1 / max(1, cores)) * 100.0)), 1)

    cpu_freq_mhz = None
    cpu_model = ''
    for freq_path in (
        '/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq',
        '/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq',
    ):
        try:
            raw = Path(freq_path).read_text(encoding='utf-8').strip()
            cpu_freq_mhz = round(int(raw) / 1000.0, 0)
            break
        except Exception:
            continue
    if cpu_freq_mhz is None:
        try:
            with open('/proc/cpuinfo', 'r', encoding='utf-8') as f:
                for line in f:
                    if line.lower().startswith('cpu mhz'):
                        cpu_freq_mhz = round(float(line.split(':', 1)[1].strip()), 0)
                    elif not cpu_model and line.lower().startswith(('model name', 'model\t')):
                        cpu_model = line.split(':', 1)[1].strip()
        except Exception:
            pass
    if not cpu_model or cpu_freq_mhz is None:
        try:
            if not cpu_model:
                r = subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True, timeout=2)
                if r.returncode == 0 and r.stdout.strip():
                    cpu_model = r.stdout.strip()
            if cpu_freq_mhz is None:
                r = subprocess.run(['sysctl', '-n', 'hw.cpufrequency'], capture_output=True, text=True, timeout=2)
                if r.returncode == 0 and r.stdout.strip().isdigit():
                    cpu_freq_mhz = round(int(r.stdout.strip()) / 1_000_000.0, 0)
        except Exception:
            pass

    temp_c = None
    for tz in ('/sys/class/thermal/thermal_zone0/temp', '/sys/class/hwmon/hwmon0/temp1_input'):
        try:
            raw = Path(tz).read_text(encoding='utf-8').strip()
            temp_c = round(int(raw) / 1000.0, 1)
            break
        except Exception:
            continue

    mem_total = mem_avail = swap_total = swap_free = 0
    try:
        with open('/proc/meminfo', 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith('MemTotal:'): mem_total = int(line.split()[1]) * 1024
                elif line.startswith('MemAvailable:'): mem_avail = int(line.split()[1]) * 1024
                elif line.startswith('SwapTotal:'): swap_total = int(line.split()[1]) * 1024
                elif line.startswith('SwapFree:'): swap_free = int(line.split()[1]) * 1024
    except Exception:
        pass
    mem_used = max(0, mem_total - mem_avail)
    if not mem_total:
        try:
            rt = subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True, timeout=2)
            rv = subprocess.run(['vm_stat'], capture_output=True, text=True, timeout=2)
            if rt.returncode == 0 and rt.stdout.strip().isdigit():
                mem_total = int(rt.stdout.strip())
            if rv.returncode == 0 and mem_total:
                page_size = 4096
                pages = {}
                for line in rv.stdout.splitlines():
                    m_ps = re.search(r'page size of (\d+) bytes', line)
                    if m_ps:
                        page_size = int(m_ps.group(1))
                    if ':' in line:
                        k, v = line.split(':', 1)
                        digits = re.sub(r'[^\d]', '', v)
                        if digits:
                            pages[k.strip()] = int(digits)
                active = pages.get('Pages active', 0)
                wired = pages.get('Pages wired down', 0)
                compressed = pages.get('Pages occupied by compressor', 0)
                mem_used = min(mem_total, (active + wired + compressed) * page_size)
        except Exception:
            pass
    mem_pct = round(100.0 * mem_used / mem_total, 1) if mem_total else 0.0

    try:
        du = shutil.disk_usage(settings.STORAGE_ROOT)
        disk_total, disk_used, disk_free = du.total, du.used, du.free
        disk_pct = round(100.0 * disk_used / disk_total, 1) if disk_total else 0.0
    except Exception:
        disk_total = disk_used = disk_free = 0
        disk_pct = 0.0

    uptime_sec = 0
    try:
        uptime_sec = int(float(Path('/proc/uptime').read_text(encoding='utf-8').split()[0]))
    except Exception:
        try:
            rb = subprocess.run(['sysctl', '-n', 'kern.boottime'], capture_output=True, text=True, timeout=2)
            m_bt = re.search(r'sec\s*=\s*(\d+)', rb.stdout or '')
            if rb.returncode == 0 and m_bt:
                uptime_sec = max(0, int(_time.time() - int(m_bt.group(1))))
        except Exception:
            pass

    return {
        'platform': platform.system(),
        'cpu_pct': cpu_pct,
        'cpu_freq_mhz': cpu_freq_mhz,
        'cpu_freq_ghz': round(cpu_freq_mhz / 1000.0, 2) if cpu_freq_mhz else None,
        'cpu_model': cpu_model or platform.processor() or platform.machine(),
        'cores': cores,
        'load': [load1, load5, load15],
        'temp_c': temp_c,
        'mem_total': mem_total,
        'mem_used': mem_used,
        'mem_pct': mem_pct,
        'swap_total': swap_total,
        'swap_used': max(0, swap_total - swap_free),
        'disk_total': disk_total,
        'disk_used': disk_used,
        'disk_free': disk_free,
        'disk_pct': disk_pct,
        'uptime_sec': uptime_sec,
    }

@login_required
@require_GET
def server_hardware(request):
    return JsonResponse(_read_server_hardware())

@login_required
@require_GET
def system_stats(request):
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({'error': 'Administrator access required.'}, status=403)
    import time as _time
    now = _time.monotonic()

    cpu_pct = 0.0
    cur_cpu = _read_cpu_times()
    if cur_cpu:
        prev_cpu = _SYS_PREV.get('cpu')
        if not prev_cpu or (now - _SYS_PREV.get('ts', 0)) > 15:
            _time.sleep(0.12)
            prev_cpu = cur_cpu
            cur_cpu = _read_cpu_times() or cur_cpu
        d_idle = cur_cpu[0] - prev_cpu[0]
        d_total = cur_cpu[1] - prev_cpu[1]
        if d_total > 0:
            cpu_pct = round(max(0.0, min(100.0, 100.0 * (1.0 - d_idle / d_total))), 1)
        _SYS_PREV['cpu'] = cur_cpu

    cores = os.cpu_count() or 1
    try:
        load1, load5, load15 = [round(x, 2) for x in os.getloadavg()]
    except Exception:
        load1 = load5 = load15 = 0.0

    temp_c = None
    for tz in ('/sys/class/thermal/thermal_zone0/temp', '/sys/class/hwmon/hwmon0/temp1_input'):
        try:
            raw = Path(tz).read_text(encoding='utf-8').strip()
            temp_c = round(int(raw) / 1000.0, 1)
            break
        except Exception:
            continue

    mem_total = mem_avail = swap_total = swap_free = 0
    try:
        with open('/proc/meminfo', 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith('MemTotal:'): mem_total = int(line.split()[1]) * 1024
                elif line.startswith('MemAvailable:'): mem_avail = int(line.split()[1]) * 1024
                elif line.startswith('SwapTotal:'): swap_total = int(line.split()[1]) * 1024
                elif line.startswith('SwapFree:'): swap_free = int(line.split()[1]) * 1024
    except Exception:
        pass
    mem_used = max(0, mem_total - mem_avail)
    mem_pct = round(100.0 * mem_used / mem_total, 1) if mem_total else 0.0

    storage_ok = True
    storage_error = ''
    try:
        storage_ready()
    except OSError as exc:
        storage_ok = False
        storage_error = str(exc)
    storage_mounted = os.path.ismount(settings.STORAGE_ROOT)

    try:
        du = shutil.disk_usage(settings.STORAGE_ROOT)
        disk_total, disk_used, disk_free = du.total, du.used, du.free
        disk_pct = round(100.0 * disk_used / disk_total, 1) if disk_total else 0.0
    except Exception:
        disk_total = disk_used = disk_free = 0
        disk_pct = 0.0

    rx_bytes, tx_bytes, ifaces = _read_net_bytes()
    rx_bps = 0.0
    tx_bps = 0.0
    prev_net = _SYS_PREV.get('net')
    dt = now - _SYS_PREV.get('ts', 0.0)
    if prev_net and 0.1 < dt < 30:
        rx_bps = max(0.0, (rx_bytes - prev_net[0]) / dt)
        tx_bps = max(0.0, (tx_bytes - prev_net[1]) / dt)
    _SYS_PREV['net'] = (rx_bytes, tx_bytes)
    _SYS_PREV['ts'] = now

    uptime_sec = 0
    try:
        uptime_sec = int(float(Path('/proc/uptime').read_text(encoding='utf-8').split()[0]))
    except Exception:
        pass

    version = '3.4.0'
    try:
        vf = settings.BASE_DIR / 'VERSION'
        if vf.is_file():
            version = vf.read_text(encoding='utf-8').strip()
    except Exception:
        pass

    return JsonResponse({
        'online': True,
        'version': version,
        'cpu_pct': cpu_pct,
        'cores': cores,
        'load': [load1, load5, load15],
        'temp_c': temp_c,
        'mem_total': mem_total,
        'mem_used': mem_used,
        'mem_pct': mem_pct,
        'swap_total': swap_total,
        'swap_used': max(0, swap_total - swap_free),
        'disk_total': disk_total,
        'disk_used': disk_used,
        'disk_free': disk_free,
        'disk_pct': disk_pct,
        'storage_ok': storage_ok,
        'storage_mounted': storage_mounted,
        'require_mount': settings.REQUIRE_MOUNT,
        'storage_error': storage_error,
        'net_rx_bps': round(rx_bps, 1),
        'net_tx_bps': round(tx_bps, 1),
        'net_rx_total': rx_bytes,
        'net_tx_total': tx_bytes,
        'ifaces': ifaces,
        'uptime_sec': uptime_sec,
        'hotspot': _hotspot_summary(),
        'services': {
            'django': _detect_service_state(['mediaserver', 'pu-mediaserver']),
            'worker': _detect_service_state(['mediaworker', 'pu-mediaworker']),
            'nginx': _detect_service_state(['nginx']),
            'dnsmasq': _detect_service_state(['dnsmasq']),
        },
        'media_counts': {
            'total': Media.objects.filter(deleted__isnull=True).count(),
            'queued': Media.objects.filter(status__in=['queued', 'processing'], deleted__isnull=True).count(),
            'failed': Media.objects.filter(status='failed', deleted__isnull=True).count(),
            'users': User.objects.filter(is_active=True).count(),
        },
    })

@login_required
@require_GET
def server_status_page(request):
    if not (request.user.is_staff or request.user.is_superuser):
        return HttpResponse('Administrator access required.', status=403)
    version = '3.4.0'
    vf = settings.BASE_DIR / 'VERSION'
    if vf.is_file():
        version = vf.read_text(encoding='utf-8').strip()
    return render(request, 'server_status.html', {'version': version, 'heading': 'Server Status'})

@login_required
@require_POST
def media_thumbnail_upload(request, pk):
    from PIL import Image
    item = get_object_or_404(Media, pk=pk, owner=request.user)
    uploaded = request.FILES.get('thumbnail')
    if not uploaded:
        messages.error(request, 'Please choose an image file (JPG, PNG, or WebP).')
        return redirect('detail', pk=item.pk)
    if uploaded.size > 5 * 1024 * 1024:
        messages.error(request, 'Thumbnail image must be 5 MB or smaller.')
        return redirect('detail', pk=item.pk)
    try:
        storage_ready()
        target = path_for(f'users/{request.user.pk}/derived/{item.id}.jpg')
        target.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(uploaded) as im:
            im.verify()
        uploaded.seek(0)
        with Image.open(uploaded) as im:
            if im.format not in ('JPEG', 'PNG', 'WEBP'):
                raise ValueError('Unsupported image format. Use JPG, PNG, or WebP.')
            im = im.convert('RGB')
            im.thumbnail((640, 640))
            im.save(target, 'JPEG', quality=86)
        item.thumb = str(target.relative_to(storage_ready()))
        pb_size = path_for(item.playback).stat().st_size if (item.playback and path_for(item.playback).is_file()) else 0
        item.derived_size = target.stat().st_size + pb_size
        item.save(update_fields=['thumb', 'derived_size'])
        messages.success(request, 'Cover thumbnail updated.')
    except Exception as exc:
        messages.error(request, f'Could not save thumbnail: {exc}')
    return redirect('detail', pk=item.pk)
