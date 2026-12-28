import hashlib, io, json, math, os, re, secrets, shutil, uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import (
    User, SiteSettings, Folder, Media, Upload, Favorite,
    Progress, Playlist, PlaylistItem, LoginAttempt, Avatar, MediaShare, ApiToken
)
from .services import allowed, usage, path_for, storage_ready, probe, guess_media_mime, DERIVED_RESERVE
from .views import (
    EXTENSIONS, safe_name, config, public_media, shuffled,
    resolve_upload_kind, apply_search_query, apply_category_tab
)


def extract_raw_token(request, allow_query=False):
    auth = request.headers.get('Authorization', '')
    if auth.lower().startswith('bearer '):
        return auth[7:].strip()
    header_tok = request.headers.get('X-API-Token', '').strip()
    if header_tok:
        return header_tok
    if allow_query and request.method == 'GET':
        return request.GET.get('token', '').strip()
    return ''


def resolve_token(request, allow_query=False):
    raw = extract_raw_token(request, allow_query=allow_query)
    if not raw:
        return None, None
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    tok = ApiToken.objects.select_related('user').filter(key_hash=digest, user__is_active=True).first()
    if not tok:
        return None, None
    return tok.user, raw


def api_user(request, allow_query=False):
    user, _ = resolve_token(request, allow_query=allow_query)
    if user:
        return user
    if getattr(request, 'user', None) and request.user.is_authenticated and request.user.is_active:
        return request.user
    return request.user


def issue_token(user, device='Android'):
    raw = secrets.token_urlsafe(36)
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    ApiToken.objects.create(key_hash=digest, user=user, device=(device or 'Android')[:120])
    return raw


def parse_body(request):
    if request.content_type and 'application/json' in request.content_type:
        try:
            return json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST.dict()


def check_destructive_password(user, password):
    now = timezone.now()
    key = hashlib.sha256(('destructive:' + str(user.pk)).encode()).hexdigest()
    attempt, _ = LoginAttempt.objects.get_or_create(key=key, defaults={'started': now})
    if now - attempt.started > timedelta(minutes=15):
        attempt.count = 0
        attempt.started = now
    if attempt.count >= 5:
        raise ValueError('Too many password attempts. Try again in 15 minutes.')
    if not user.check_password(password or ''):
        attempt.count += 1
        attempt.save()
        raise ValueError('Incorrect password. No files were changed.')
    attempt.delete()


def serialize_user(user, request=None):
    used = usage(user)
    has_avatar = Avatar.objects.filter(user=user).exists()
    avatar_path = f'/avatar/{quote(user.username)}/' if has_avatar else None
    return {
        'id': user.pk,
        'username': user.username,
        'email': user.email,
        'bio': user.bio,
        'quota': user.quota,
        'used': used,
        'percent': min(100, round(100 * used / max(1, user.quota))),
        'avatar_url': request.build_absolute_uri(avatar_path) if (request and avatar_path) else avatar_path,
    }


def serialize_media(item, request=None, fav_ids=None, raw_token=''):
    token_suffix = f'?token={quote(raw_token)}' if raw_token and not item.public else ''
    dl_suffix = f'?download=1&token={quote(raw_token)}' if raw_token and not item.public else '?download=1'
    stream_path = reverse('stream', args=[item.pk]) + token_suffix
    download_path = reverse('stream', args=[item.pk]) + dl_suffix
    thumb_path = (reverse('thumb', args=[item.pk]) + token_suffix) if (item.thumb and not item.deleted) else None
    detail_path = reverse('detail', args=[item.pk])
    return {
        'id': str(item.pk),
        'title': item.title,
        'filename': item.filename,
        'description': item.description,
        'kind': item.kind,
        'kind_display': item.get_kind_display(),
        'ext_badge': item.ext_badge,
        'mime': item.mime,
        'public': item.public,
        'status': item.status,
        'error': item.error,
        'size': item.size,
        'duration': item.duration,
        'width': item.width,
        'height': item.height,
        'folder_id': item.folder_id,
        'created': item.created.isoformat() if item.created else None,
        'deleted': item.deleted.isoformat() if item.deleted else None,
        'favorited': (item.pk in fav_ids) if fav_ids is not None else False,
        'owner': {
            'username': item.owner.username,
            'bio': item.owner.bio,
        },
        'stream_path': stream_path,
        'stream_url': request.build_absolute_uri(stream_path) if request else stream_path,
        'download_url': request.build_absolute_uri(download_path) if request else download_path,
        'thumb_path': thumb_path,
        'thumb_url': (request.build_absolute_uri(thumb_path) if request else thumb_path) if thumb_path else None,
        'detail_url': request.build_absolute_uri(detail_path) if request else detail_path,
    }


@require_GET
def ping(request):
    user = api_user(request, allow_query=True)
    authed = bool(user and user.is_authenticated and user.is_active)
    return JsonResponse({
        'ok': True,
        'server': 'Media Server',
        'version': '1.9',
        'registration_open': config().registration_open,
        'max_file_bytes': settings.MAX_FILE_BYTES,
        'chunk_bytes': settings.CHUNK_BYTES,
        'supported_kinds': list(EXTENSIONS.keys()),
        'authenticated': authed,
        'user': serialize_user(user, request) if authed else None,
    })


@csrf_exempt
@require_POST
def api_login(request):
    data = parse_body(request)
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    device = (data.get('device') or 'Android').strip()
    now = timezone.now()
    ip = request.META.get('REMOTE_ADDR', '')
    if settings.USE_X_ACCEL and ip in ('127.0.0.1', '::1'):
        ip = request.META.get('HTTP_X_REAL_IP', ip)
    keys = [hashlib.sha256(x.encode()).hexdigest() for x in ('ip:' + ip, 'user:' + username.casefold())]
    with transaction.atomic():
        attempts = []
        for key in keys:
            a, _ = LoginAttempt.objects.get_or_create(key=key, defaults={'started': now})
            if now - a.started > timedelta(minutes=15):
                a.count = 0
                a.started = now
            attempts.append(a)
        if any(a.count >= 15 for a in attempts):
            return JsonResponse({'error': 'Try again in 15 minutes'}, status=429)
        for a in attempts:
            a.count += 1
            a.save()
    candidate = User.objects.filter(username__iexact=username).first()
    auth_username = candidate.username if candidate else username
    user = authenticate(request, username=auth_username, password=password)
    if not user or not user.is_active:
        return JsonResponse({'error': 'Invalid username or password.'}, status=401)
    LoginAttempt.objects.filter(key=keys[1]).delete()
    token = issue_token(user, device=device)
    return JsonResponse({
        'token': token,
        'user': serialize_user(user, request),
    })


@csrf_exempt
@require_POST
def api_signup(request):
    if not config().registration_open:
        return JsonResponse({'error': 'Registration is closed.'}, status=403)
    data = parse_body(request)
    username = (data.get('username') or '').strip()
    email = (data.get('email') or '').strip()
    password = data.get('password') or ''
    device = (data.get('device') or 'Android').strip()
    now = timezone.now()
    ip = request.META.get('REMOTE_ADDR', '')
    if settings.USE_X_ACCEL and ip in ('127.0.0.1', '::1'):
        ip = request.META.get('HTTP_X_REAL_IP', ip)
    keys = [hashlib.sha256(x.encode()).hexdigest() for x in ('ip:' + ip, 'user:' + username.casefold())]
    with transaction.atomic():
        attempts = []
        for key in keys:
            a, _ = LoginAttempt.objects.get_or_create(key=key, defaults={'started': now})
            if now - a.started > timedelta(minutes=15):
                a.count = 0
                a.started = now
            attempts.append(a)
        if any(a.count >= 15 for a in attempts):
            return JsonResponse({'error': 'Try again in 15 minutes'}, status=429)
        for a in attempts:
            a.count += 1
            a.save()
    if not username:
        return JsonResponse({'error': 'Username is required.'}, status=400)
    if User.objects.filter(username__iexact=username).exists():
        return JsonResponse({'error': 'This username is already taken.'}, status=400)
    try:
        User._meta.get_field('username').run_validators(username)
        temp_user = User(username=username, email=email)
        validate_password(password, user=temp_user)
        with transaction.atomic():
            user = User.objects.create_user(username=username, email=email, password=password)
    except ValidationError as e:
        return JsonResponse({'error': ' '.join(e.messages)}, status=400)
    except IntegrityError:
        return JsonResponse({'error': 'This username is already taken.'}, status=400)
    LoginAttempt.objects.filter(key=keys[1]).delete()
    token = issue_token(user, device=device)
    return JsonResponse({
        'token': token,
        'user': serialize_user(user, request),
    }, status=201)


@csrf_exempt
@require_POST
def api_logout(request):
    raw = extract_raw_token(request)
    if raw:
        digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
        ApiToken.objects.filter(key_hash=digest).delete()
    if getattr(request, 'user', None) and request.user.is_authenticated:
        logout(request)
    return JsonResponse({'ok': True})


@csrf_exempt
@require_POST
def api_web_session(request):
    user, _ = resolve_token(request)
    if not user:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    login(request, user)
    return JsonResponse({'ok': True, 'user': serialize_user(user, request)})


@require_GET
def api_feed(request):
    user, raw_token = resolve_token(request, allow_query=True)
    if not user and request.user.is_authenticated and request.user.is_active:
        user = request.user
    authed = bool(user and user.is_authenticated and user.is_active)
    effective_user = user if authed else request.user

    section = request.GET.get('section', 'home')
    tab = request.GET.get('tab', '').strip().lower()
    username = request.GET.get('username', '').strip() or None
    private_shorts = section == 'short' and request.GET.get('visibility') == 'private'
    personal = private_shorts or section in ('library', 'trash', 'favorites', 'history', 'playlists', 'photo', 'shared')
    if personal and not authed:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    items = allowed(effective_user)
    heading = {
        'home': 'Discover something worth playing.',
        'video': 'Videos',
        'short': 'Shorts',
        'music': 'Music & MP3',
        'photo': 'My photos',
        'images': 'Images',
        'app': 'Apps & Downloads',
        'file': 'All Files & Documents',
        'library': 'Your space. Your media.',
        'trash': 'Trash',
        'favorites': 'Favorites',
        'history': 'Continue watching',
        'playlists': 'Playlists',
        'shared': 'Shared with me',
    }.get(section, 'Media')

    folders = None
    current = None
    playlist = None
    q = request.GET.get('q', '').strip()[:200]

    if section == 'trash':
        items = Media.objects.filter(owner=effective_user, deleted__isnull=False)
    elif section == 'library':
        items = items.filter(owner=effective_user)
        if request.GET.get('folder'):
            current = get_object_or_404(Folder, pk=request.GET['folder'], owner=effective_user)
            items = items.filter(folder=current)
        folders = Folder.objects.filter(owner=effective_user, parent=current).order_by('name')
    elif section == 'favorites':
        items = items.filter(favorite__user=effective_user)
    elif section == 'history':
        items = items.filter(progress__user=effective_user).order_by('-progress__updated')
    elif section == 'playlists':
        if request.GET.get('playlist'):
            playlist = get_object_or_404(Playlist, pk=request.GET['playlist'], owner=effective_user)
            items = items.filter(playlistitem__playlist=playlist).order_by('playlistitem__id')
        else:
            items = items.none()
    elif section == 'shared':
        items = items.filter(public=False, status='ready', shares__recipient=effective_user, shares__enabled=True).exclude(owner=effective_user).distinct()
    elif private_shorts:
        items = items.filter(kind='short', public=False, status='ready', owner__is_active=True)
    elif section == 'photo':
        items = items.filter(owner=effective_user, kind='photo')
    else:
        if (q or tab or section in ('images', 'app', 'file')) and authed and not username:
            items = Media.objects.filter(
                Q(public=True, status='ready', deleted__isnull=True, owner__is_active=True) |
                Q(owner=effective_user, status='ready', deleted__isnull=True)
            )
        else:
            items = public_media()
        if section in ('video', 'short', 'music', 'app'):
            items = items.filter(kind=section)
        elif section == 'images':
            items = apply_category_tab(items, 'images')
        elif section == 'file':
            items = items.filter(kind__in=['file', 'app'])

    creator = None
    if username:
        creator = get_object_or_404(User, username__iexact=username, is_active=True)
        items = items.filter(owner=creator, public=True, status='ready')
        heading = '@' + creator.username

    if q:
        items = apply_search_query(items, q)
    if tab:
        items = apply_category_tab(items, tab)
    if section == 'library':
        if request.GET.get('visibility') == 'private':
            items = items.filter(public=False)
        elif request.GET.get('visibility') == 'public' or request.GET.get('published'):
            items = items.filter(public=True)
        if request.GET.get('kind') in EXTENSIONS:
            items = items.filter(kind=request.GET['kind'])

    feed_seed = request.GET.get('seed', '')
    if not re.fullmatch(r'[a-f0-9]{32}', feed_seed):
        feed_seed = uuid.uuid4().hex
    if section in ('home', 'short') and not username and not q and not tab and request.GET.get('sort', 'random') == 'random':
        items = shuffled(items, feed_seed)
    if request.GET.get('sort') == 'title':
        items = items.order_by('title', 'id')
    elif request.GET.get('sort') == 'recent':
        items = items.order_by('-created', '-id')

    items = items.select_related('owner')
    page_obj = Paginator(items, 12 if section == 'short' else 24).get_page(request.GET.get('page'))
    fav_ids = set(Favorite.objects.filter(user=effective_user, media__in=page_obj.object_list).values_list('media_id', flat=True)) if authed else set()

    payload = {
        'section': section,
        'tab': tab or 'all',
        'heading': heading,
        'private_shorts': private_shorts,
        'feed_seed': feed_seed,
        'q': q,
        'page': page_obj.number,
        'num_pages': page_obj.paginator.num_pages,
        'total_items': page_obj.paginator.count,
        'has_next': page_obj.has_next(),
        'has_previous': page_obj.has_previous(),
        'items': [serialize_media(m, request, fav_ids=fav_ids, raw_token=raw_token or '') for m in page_obj.object_list],
        'current_folder': {'id': current.pk, 'name': current.name, 'parent_id': current.parent_id} if current else None,
        'folders': [{'id': f.pk, 'name': f.name, 'parent_id': f.parent_id} for f in folders] if folders is not None else [],
        'playlist': {'id': playlist.pk, 'name': playlist.name} if playlist else None,
    }
    if authed:
        payload['all_folders'] = [{'id': f.pk, 'name': f.name, 'parent_id': f.parent_id} for f in Folder.objects.filter(owner=effective_user).order_by('name')]
        payload['playlists'] = [{'id': p.pk, 'name': p.name} for p in Playlist.objects.filter(owner=effective_user)]
        payload['user'] = serialize_user(effective_user, request)
    return JsonResponse(payload)


@require_GET
def api_media_detail(request, pk):
    user, raw_token = resolve_token(request, allow_query=True)
    if not user and request.user.is_authenticated and request.user.is_active:
        user = request.user
    authed = bool(user and user.is_authenticated and user.is_active)
    effective_user = user if authed else request.user

    item = get_object_or_404(allowed(effective_user).select_related('owner'), pk=pk)
    prog = Progress.objects.filter(user=effective_user, media=item).first() if authed else None
    fav_ids = set(Favorite.objects.filter(user=effective_user).values_list('media_id', flat=True)) if authed else set()
    recommendation_pool = public_media() if item.public else allowed(effective_user).filter(public=False, status='ready', owner__is_active=True)
    recommendations = list(recommendation_pool.select_related('owner').filter(kind='video').exclude(pk=item.pk).order_by('?')[:10]) if item.kind == 'video' else []
    next_item = recommendations[0] if recommendations else None

    data = {
        'item': serialize_media(item, request, fav_ids=fav_ids, raw_token=raw_token or ''),
        'position': prog.seconds if prog else 0,
        'recommendations': [serialize_media(r, request, fav_ids=fav_ids, raw_token=raw_token or '') for r in recommendations],
        'next_item': serialize_media(next_item, request, fav_ids=fav_ids, raw_token=raw_token or '') if next_item else None,
        'playlists': [{'id': p.pk, 'name': p.name} for p in Playlist.objects.filter(owner=effective_user)] if authed else [],
        'is_owner': authed and item.owner_id == effective_user.pk,
    }
    if authed and item.owner_id == effective_user.pk:
        data['shares'] = [
            {
                'id': s.pk,
                'recipient': s.recipient.username,
                'enabled': s.enabled,
                'updated': s.updated.isoformat(),
            }
            for s in MediaShare.objects.filter(media=item).select_related('recipient').order_by('-updated')
        ]
    return JsonResponse(data)


@csrf_exempt
@require_POST
def api_media_action(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    _, raw_token = resolve_token(request)
    data = parse_body(request)
    action = data.get('action')
    with transaction.atomic():
        m = get_object_or_404(Media, pk=pk, owner=user)
        try:
            if action in ('trash', 'delete'):
                check_destructive_password(user, data.get('password', ''))
            if action == 'rename':
                name = safe_name(data.get('name', ''))
                if Path(name).suffix.lower() != Path(m.filename).suffix.lower():
                    raise ValueError('Keep the original file extension.')
                m.filename = name
            elif action == 'edit':
                m.title = safe_name(data.get('title', ''), 200)
                m.description = (data.get('description') or '')[:3000]
            elif action == 'publish':
                if m.status != 'ready' or m.deleted:
                    raise ValueError('Only ready files can be published.')
                m.public = True
            elif action == 'unpublish':
                m.public = False
            elif action == 'trash':
                m.deleted = timezone.now()
                m.public = False
                m.shares.update(enabled=False)
            elif action == 'restore':
                m.deleted = None
                m.public = False
            elif action == 'move':
                folder_id = data.get('folder')
                m.folder = get_object_or_404(Folder, pk=folder_id, owner=user) if folder_id else None
            elif action == 'retry':
                if m.status != 'failed':
                    raise ValueError('Only failed files can be retried.')
                m.status = 'queued'
                m.error = ''
                m.attempts = 0
            elif action == 'delete':
                if not m.deleted:
                    raise ValueError('Move this file to Trash first.')
                if m.status == 'processing':
                    raise ValueError('Wait for processing before permanently deleting.')
                path_for(m.key).unlink(missing_ok=True)
                if m.thumb:
                    path_for(m.thumb).unlink(missing_ok=True)
                if m.playback:
                    path_for(m.playback).unlink(missing_ok=True)
                m.delete()
                return JsonResponse({'ok': True, 'deleted_permanently': True})
            else:
                raise ValueError('Unknown action')
            m.save()
        except (ValueError, OSError) as e:
            return JsonResponse({'error': str(e)}, status=400)
    return JsonResponse({
        'ok': True,
        'deleted_permanently': False,
        'item': serialize_media(m, request, raw_token=raw_token or ''),
    })


@csrf_exempt
@require_POST
def api_favorite(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    m = get_object_or_404(allowed(user), pk=pk)
    obj, new = Favorite.objects.get_or_create(user=user, media=m)
    if not new:
        obj.delete()
    return JsonResponse({'saved': new})


@csrf_exempt
@require_POST
def api_progress(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    m = get_object_or_404(allowed(user), pk=pk, status='ready')
    data = parse_body(request)
    try:
        seconds = float(data.get('seconds', 0))
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError
        seconds = min(seconds, m.duration) if m.duration else seconds
    except (ValueError, TypeError):
        return JsonResponse({'error': 'Invalid position'}, status=400)
    Progress.objects.update_or_create(user=user, media=m, defaults={'seconds': seconds})
    return JsonResponse({'ok': True, 'seconds': seconds})


@require_GET
def api_shared(request):
    user, raw_token = resolve_token(request, allow_query=True)
    if not user and request.user.is_authenticated and request.user.is_active:
        user = request.user
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    owned = MediaShare.objects.filter(media__owner=user, media__deleted__isnull=True).select_related('media', 'recipient').order_by('-updated', '-pk')
    received = allowed(user).select_related('owner').filter(public=False, status='ready', shares__recipient=user, shares__enabled=True).exclude(owner=user).distinct()
    return JsonResponse({
        'owned_shares': [
            {
                'id': s.pk,
                'media_id': str(s.media.pk),
                'media_title': s.media.title,
                'media_kind': s.media.get_kind_display(),
                'media_public': s.media.public,
                'recipient': s.recipient.username,
                'recipient_active': s.recipient.is_active,
                'enabled': s.enabled,
            }
            for s in owned[:100]
        ],
        'received': [serialize_media(m, request, raw_token=raw_token or '') for m in received[:100]],
    })


@csrf_exempt
@require_POST
def api_share_action(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    data = parse_body(request)
    action = data.get('action')
    if action not in ('grant', 'access', 'deny'):
        return JsonResponse({'error': 'Unknown sharing action'}, status=400)
    with transaction.atomic():
        media = get_object_or_404(Media.objects.select_for_update(), pk=pk, owner=user, deleted__isnull=True, kind__in=['video', 'short'])
        if action != 'deny' and (media.public or media.status != 'ready'):
            return JsonResponse({'error': 'Only ready, private videos and Shorts can be shared. Make this file private first.'}, status=400)
        if action == 'grant':
            username = (data.get('username') or '').strip()
            recipient = User.objects.filter(username__iexact=username, is_active=True).first()
            if not recipient or recipient.pk == user.pk:
                return JsonResponse({'error': 'Enter the exact username of another active account.'}, status=400)
            share, _ = MediaShare.objects.update_or_create(media=media, recipient=recipient, defaults={'enabled': True})
            return JsonResponse({'ok': True, 'share_id': share.pk, 'recipient': recipient.username, 'enabled': True})
        else:
            share = get_object_or_404(MediaShare, pk=data.get('share'), media=media)
            if action == 'access' and not share.recipient.is_active:
                return JsonResponse({'error': 'This account is inactive.'}, status=400)
            share.enabled = (action == 'access')
            share.save(update_fields=['enabled', 'updated'])
            return JsonResponse({'ok': True, 'share_id': share.pk, 'enabled': share.enabled})


@require_GET
def api_folders(request):
    user = api_user(request, allow_query=True)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    folders = Folder.objects.filter(owner=user).order_by('name')
    return JsonResponse({
        'folders': [{'id': f.pk, 'name': f.name, 'parent_id': f.parent_id} for f in folders]
    })


@csrf_exempt
@require_POST
def api_folder_action(request):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    data = parse_body(request)
    action = data.get('action', 'create')
    try:
        with transaction.atomic():
            f = get_object_or_404(Folder, pk=data.get('id'), owner=user) if action != 'create' else Folder(owner=user)
            if action == 'delete':
                if Folder.objects.filter(parent=f).exists() or Media.objects.filter(folder=f).exists() or Upload.objects.filter(folder=f).exists():
                    raise ValueError('Folder must be empty before deletion.')
                f.delete()
                return JsonResponse({'ok': True, 'deleted': True})
            else:
                if action in ('create', 'rename'):
                    f.name = safe_name(data.get('name', ''), 120)
                if action in ('create', 'move'):
                    parent_id = data.get('parent')
                    parent = get_object_or_404(Folder, pk=parent_id, owner=user) if parent_id else None
                    cursor = parent
                    while cursor:
                        if cursor.pk == f.pk:
                            raise ValueError('A folder cannot be moved inside itself.')
                        cursor = cursor.parent
                    f.parent = parent
                f.save()
                return JsonResponse({'ok': True, 'folder': {'id': f.pk, 'name': f.name, 'parent_id': f.parent_id}})
    except ValueError as e:
        return JsonResponse({'error': str(e)}, status=400)


@require_GET
def api_playlists(request):
    user = api_user(request, allow_query=True)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    playlists = Playlist.objects.filter(owner=user)
    return JsonResponse({
        'playlists': [{'id': p.pk, 'name': p.name} for p in playlists]
    })


@csrf_exempt
@require_POST
def api_playlist_action(request):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    data = parse_body(request)
    action = data.get('action')
    if action == 'create':
        try:
            p = Playlist.objects.create(owner=user, name=safe_name(data.get('name', ''), 100))
            return JsonResponse({'ok': True, 'playlist': {'id': p.pk, 'name': p.name}})
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)
    else:
        p = get_object_or_404(Playlist, pk=data.get('playlist'), owner=user)
        if action == 'delete':
            p.delete()
            return JsonResponse({'ok': True, 'deleted': True})
        elif action == 'add':
            m = get_object_or_404(allowed(user), pk=data.get('media'))
            PlaylistItem.objects.get_or_create(playlist=p, media=m)
            return JsonResponse({'ok': True})
        elif action == 'remove':
            PlaylistItem.objects.filter(playlist=p, media_id=data.get('media')).delete()
            return JsonResponse({'ok': True})
        return JsonResponse({'error': 'Unknown playlist action'}, status=400)


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def api_profile(request):
    user = api_user(request, allow_query=(request.method == 'GET'))
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    if request.method == 'GET':
        return JsonResponse({'user': serialize_user(user, request)})
    data = parse_body(request)
    if data.get('action') == 'password':
        old_pw = data.get('old_password') or ''
        new_pw = data.get('new_password') or data.get('new_password1') or ''
        if not user.check_password(old_pw):
            return JsonResponse({'error': 'Current password is incorrect.'}, status=400)
        try:
            validate_password(new_pw, user=user)
            user.set_password(new_pw)
            user.save()
            return JsonResponse({'ok': True})
        except ValidationError as e:
            return JsonResponse({'error': ' '.join(e.messages)}, status=400)
    else:
        name = (data.get('username') or '').strip()
        try:
            user._meta.get_field('username').run_validators(name)
            if not name:
                raise ValueError('Username is required.')
            if User.objects.filter(username__iexact=name).exclude(pk=user.pk).exists():
                raise ValueError('Username is taken.')
            user.username = name
            user.bio = (data.get('bio') or '')[:300]
            with transaction.atomic():
                user.save()
            return JsonResponse({'ok': True, 'user': serialize_user(user, request)})
        except (ValidationError, ValueError, IntegrityError) as e:
            return JsonResponse({'error': str(e)}, status=400)


@csrf_exempt
@require_POST
def api_avatar_upload(request):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    try:
        uploaded = request.FILES.get('avatar')
        if not uploaded or uploaded.size > 2 * 1024 ** 2:
            raise ValueError('Choose an image smaller than 2 MB.')
        with Image.open(uploaded) as im:
            if im.width * im.height > 20_000_000:
                raise ValueError('Image dimensions are too large.')
            im = ImageOps.fit(ImageOps.exif_transpose(im).convert('RGB'), (256, 256))
            out = io.BytesIO()
            im.save(out, 'JPEG', quality=85)
            data = out.getvalue()
        key = f'users/{user.pk}/avatar/{uuid.uuid4()}.jpg'
        with transaction.atomic():
            old = Avatar.objects.filter(user=user).first()
            if usage(user) + len(data) - (old.size if old else 0) > user.quota:
                raise ValueError('Not enough account storage.')
            p = path_for(key)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            Avatar.objects.update_or_create(user=user, defaults={'key': key, 'size': len(data)})
            if old:
                transaction.on_commit(lambda: path_for(old.key).unlink(missing_ok=True))
        return JsonResponse({'ok': True, 'user': serialize_user(user, request)})
    except (ValueError, OSError, UnidentifiedImageError) as e:
        return JsonResponse({'error': str(e)}, status=400)


@csrf_exempt
@require_POST
def api_upload_start(request):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    try:
        root = storage_ready()
        data = parse_body(request)
        name = safe_name(data.get('name', ''))
        size = int(data.get('size', 0))
        kind = resolve_upload_kind(data.get('kind'), name)
        if size <= 0 or size > settings.MAX_FILE_BYTES:
            raise ValueError('File exceeds the allowed size or is empty.')
        folder = get_object_or_404(Folder, pk=data['folder'], owner=user) if data.get('folder') else None
        with transaction.atomic():
            if Upload.objects.count() >= settings.UPLOAD_LIMIT or Upload.objects.filter(owner=user).count() >= 2:
                return JsonResponse({'error': 'Upload slots are busy. Waiting…'}, status=429)
            if usage(user) + size + DERIVED_RESERVE > user.quota:
                raise ValueError('Not enough account storage.')
            reserved = sum(Upload.objects.values_list('size', flat=True))
            if shutil.disk_usage(root).free < reserved + size + 64 * 1024 ** 2:
                raise ValueError('Not enough free disk space.')
            u = Upload.objects.create(owner=user, folder=folder, filename=name, size=size, kind=kind)
        return JsonResponse({'id': str(u.id), 'chunk_size': settings.CHUNK_BYTES, 'kind': kind})
    except (ValueError, TypeError, KeyError) as e:
        return JsonResponse({'error': str(e)}, status=400)
    except OSError as e:
        return JsonResponse({'error': str(e)}, status=503)


@csrf_exempt
@require_POST
def api_upload_chunk(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    try:
        if int(request.META.get('CONTENT_LENGTH') or 0) > settings.CHUNK_BYTES:
            return JsonResponse({'error': 'Chunk too large'}, status=413)
        payload = request.body
        if not payload or len(payload) > settings.CHUNK_BYTES:
            return JsonResponse({'error': 'Invalid chunk size'}, status=400)
        offset = int(request.GET.get('offset', '-1'))
        with transaction.atomic():
            u = get_object_or_404(Upload, pk=pk, owner=user)
            if offset != u.offset:
                return JsonResponse({'error': 'Offset mismatch', 'offset': u.offset}, status=409)
            if u.offset + len(payload) > u.size:
                return JsonResponse({'error': 'Upload exceeds reserved size'}, status=400)
            p = path_for(f'tmp/{u.id}.part')
            p.parent.mkdir(exist_ok=True)
            with open(p, 'r+b' if p.exists() else 'wb') as f:
                f.seek(u.offset)
                f.write(payload)
                f.truncate()
                f.flush()
                os.fsync(f.fileno())
            u.offset += len(payload)
            u.save()
        return JsonResponse({'offset': u.offset})
    except ValueError:
        return JsonResponse({'error': 'Invalid offset'}, status=400)
    except OSError:
        return JsonResponse({'error': 'Storage unavailable or full'}, status=503)


@csrf_exempt
@require_POST
def api_upload_finish(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    existing = Media.objects.filter(pk=pk, owner=user).first()
    if existing:
        return JsonResponse({'url': reverse('detail', args=[existing.id]), 'id': str(existing.id)})
    data = parse_body(request)
    want_public = bool(data.get('public'))
    try:
        with transaction.atomic():
            u = get_object_or_404(Upload, pk=pk, owner=user)
            if u.offset != u.size:
                return JsonResponse({'error': 'Upload is incomplete'}, status=400)
            source = path_for(f'tmp/{u.id}.part')
            if not source.is_file() or source.stat().st_size != u.size:
                return JsonResponse({'error': 'Upload data missing'}, status=400)
            key = f'users/{user.pk}/originals/{u.id}{Path(u.filename).suffix.lower()}'
            target = path_for(key)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.unlink()
            os.link(source, target)
            m = Media.objects.create(
                id=u.id, owner=user, folder=u.folder, filename=u.filename,
                title=Path(u.filename).stem[:200], kind=u.kind, size=u.size, key=key,
                mime=guess_media_mime(u.filename), public=want_public
            )
            u.delete()
            transaction.on_commit(lambda: source.unlink(missing_ok=True))
        if m.kind in ('app', 'file') or (m.kind == 'photo' and want_public):
            try:
                probe(m)
            except Exception as e:
                m.status = 'failed'
                m.public = False
                m.error = str(e)[:500]
                m.save(update_fields=['status', 'public', 'error'])
        return JsonResponse({'url': reverse('detail', args=[m.id]), 'id': str(m.id), 'status': m.status, 'public': m.public})
    except OSError:
        return JsonResponse({'error': 'Storage unavailable or full'}, status=503)


@csrf_exempt
@require_POST
def api_upload_cancel(request, pk):
    user = api_user(request)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    try:
        with transaction.atomic():
            u = get_object_or_404(Upload, pk=pk, owner=user)
            path_for(f'tmp/{u.id}.part').unlink(missing_ok=True)
            u.delete()
        return JsonResponse({'ok': True})
    except OSError:
        return JsonResponse({'error': 'Storage unavailable'}, status=503)


@require_GET
def api_media_status(request, pk):
    user = api_user(request, allow_query=True)
    if not user or not user.is_authenticated or not user.is_active:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    m = get_object_or_404(Media, pk=pk, owner=user)
    return JsonResponse({'status': m.status, 'error': m.error, 'public': m.public})
