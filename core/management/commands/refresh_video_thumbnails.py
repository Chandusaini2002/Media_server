import fcntl
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from core.models import Media
from core.services import path_for, video_thumbnail, storage_ready

class Command(BaseCommand):
    help = 'Refresh ready regular-video thumbnails at 1:00, or midpoint for videos <=60 seconds. Preserves originals and visibility.'

    def handle(self, *args, **options):
        with open(settings.BASE_DIR / '.worker.lock', 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CommandError('Stop mediaworker before refreshing thumbnails.')
            storage_ready()
            success = failed = 0
            for media in Media.objects.filter(kind='video',status='ready',deleted__isnull=True).iterator():
                try:
                    key=f'users/{media.owner_id}/derived/{media.pk}.jpg'
                    target=path_for(key)
                    video_thumbnail(media,path_for(media.playback or media.key),target)
                    Media.objects.filter(pk=media.pk).update(thumb=key,derived_size=target.stat().st_size+(path_for(media.playback).stat().st_size if media.playback else 0))
                    success += 1
                except Exception as error:
                    failed += 1
                    self.stderr.write(f'{media.pk}: {error}')
            self.stdout.write(f'Thumbnails refreshed: {success}; failed: {failed}.')
            if failed:
                raise CommandError('Some thumbnails could not be refreshed. Review the errors above.')
