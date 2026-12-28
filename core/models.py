import uuid
from pathlib import Path
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower

KIND_CHOICES = [
    ('video', 'Video'),
    ('short', 'Short'),
    ('music', 'Music'),
    ('photo', 'Photo'),
    ('app', 'App'),
    ('file', 'File'),
]

TEXT_EXTENSIONS = {
    '.txt', '.md', '.log', '.json', '.csv', '.tsv', '.xml',
    '.yaml', '.yml', '.ini', '.cfg', '.conf', '.py', '.js',
    '.ts', '.html', '.css', '.sh', '.bat', '.sql',
}

class User(AbstractUser):
    bio = models.CharField(max_length=300, blank=True)
    quota = models.PositiveBigIntegerField(default=settings.DEFAULT_QUOTA)
    class Meta:
        constraints = [models.UniqueConstraint(Lower('username'),name='username_case_insensitive')]

class SiteSettings(models.Model):
    registration_open = models.BooleanField(default=True)
    trash_days = models.PositiveIntegerField(default=30)

class Folder(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    parent = models.ForeignKey('self',null=True,blank=True,on_delete=models.PROTECT)
    def __str__(self): return self.name

class Media(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    folder = models.ForeignKey(Folder,null=True,blank=True,on_delete=models.SET_NULL)
    filename = models.CharField(max_length=240)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True,max_length=3000)
    kind = models.CharField(max_length=10,choices=KIND_CHOICES)
    public = models.BooleanField(default=False)
    status = models.CharField(max_length=12,default='queued')
    key = models.CharField(max_length=300)
    playback = models.CharField(max_length=300,blank=True)
    thumb = models.CharField(max_length=300,blank=True)
    mime = models.CharField(max_length=80,default='application/octet-stream')
    size = models.PositiveBigIntegerField(default=0)
    derived_size = models.PositiveBigIntegerField(default=0)
    duration = models.FloatField(default=0)
    views_count = models.PositiveIntegerField(default=0)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=500,blank=True)
    attempts = models.PositiveIntegerField(default=0)
    job_started = models.DateTimeField(null=True,blank=True)
    created = models.DateTimeField(auto_now_add=True)
    deleted = models.DateTimeField(null=True,blank=True)

    @property
    def ext_badge(self):
        ext = Path(self.filename or '').suffix.lower().lstrip('.')
        return ext.upper()[:8] if ext else self.kind.upper()

    @property
    def is_text_file(self):
        return Path(self.filename or '').suffix.lower() in TEXT_EXTENSIONS

    class Meta:
        ordering = ['-created','-id']
        indexes = [models.Index(fields=['public','status','deleted','kind']),models.Index(fields=['owner','created'])]

class Upload(models.Model):
    id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    folder = models.ForeignKey(Folder,null=True,on_delete=models.SET_NULL)
    filename = models.CharField(max_length=240)
    kind = models.CharField(max_length=10)
    size = models.PositiveBigIntegerField()
    offset = models.PositiveBigIntegerField(default=0)
    updated = models.DateTimeField(auto_now=True)

class Playlist(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    name = models.CharField(max_length=100)

class PlaylistItem(models.Model):
    playlist = models.ForeignKey(Playlist,on_delete=models.CASCADE)
    media = models.ForeignKey(Media,on_delete=models.CASCADE)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['playlist','media'],name='playlist_media_unique')]

class Favorite(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    media = models.ForeignKey(Media,on_delete=models.CASCADE)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['user','media'],name='favorite_unique')]

class Progress(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    media = models.ForeignKey(Media,on_delete=models.CASCADE)
    seconds = models.FloatField(default=0)
    updated = models.DateTimeField(auto_now=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['user','media'],name='progress_unique')]

class LoginAttempt(models.Model):
    key = models.CharField(max_length=64,unique=True)
    count = models.PositiveIntegerField(default=0)
    started = models.DateTimeField()

class Avatar(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    key = models.CharField(max_length=300)
    size = models.PositiveIntegerField(default=0)


class MediaShare(models.Model):
    media = models.ForeignKey(Media, on_delete=models.CASCADE, related_name='shares')
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='received_media_shares')
    enabled = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['media', 'recipient'], name='media_recipient_share_unique')]


class ApiToken(models.Model):
    key_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='api_tokens')
    device = models.CharField(max_length=120, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(auto_now=True)


class Message(models.Model):
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sent_messages')
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='received_messages')
    body = models.TextField(max_length=4000)
    created = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)

    class Meta:
        ordering = ['created', 'id']


class Follow(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='following_set')
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='follower_set')
    source = models.CharField(max_length=40, default='reels')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'creator')
        ordering = ['-created', '-id']


class MediaLike(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='media_likes')
    media = models.ForeignKey(Media, on_delete=models.CASCADE, related_name='likes')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'media')


class MediaComment(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='media_comments')
    media = models.ForeignKey(Media, on_delete=models.CASCADE, related_name='comments')
    body = models.TextField(max_length=2000)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created', '-id']
