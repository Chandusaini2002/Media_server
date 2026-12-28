import fcntl, time
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction, close_old_connections
from django.utils import timezone
from django.conf import settings
from core.models import Media, Upload, SiteSettings, LoginAttempt
from core.services import path_for, probe, storage_ready
class Command(BaseCommand):
    help='Run one media worker. --once processes at most one item and exits.'
    def add_arguments(self,parser):parser.add_argument('--once',action='store_true')
    def handle(self,*args,**options):
        lock=open(settings.BASE_DIR/'.worker.lock','a')
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:self.stderr.write('Another worker is already running.');return
        while True:
            close_old_connections()
            try:
                storage_ready();now=timezone.now()
                Media.objects.filter(status='processing',job_started__lt=now-timedelta(minutes=10)).update(status='queued')
                with transaction.atomic():
                    m=Media.objects.filter(status='queued',deleted__isnull=True,owner__is_active=True).order_by('created').first()
                    if m:m.status='processing';m.attempts+=1;m.job_started=now;m.save()
                if m:
                    try:probe(m)
                    except Exception as e:
                        m.status='queued' if m.attempts<3 else 'failed'
                        if m.status=='failed':m.public=False
                        m.error=str(e)[:500];m.save(update_fields=['status','error','public'])
                        self.stderr.write(f'{m.id}: {m.error}')
                    self.stdout.write(f'{m.id}: {m.status}')
                with transaction.atomic():
                    for u in Upload.objects.filter(updated__lt=now-timedelta(hours=2)):
                        path_for(f'tmp/{u.id}.part').unlink(missing_ok=True);u.delete()
                    cfg=SiteSettings.objects.first();days=cfg.trash_days if cfg else 30
                    for item in Media.objects.filter(deleted__lt=now-timedelta(days=days)).exclude(status='processing'):
                        path_for(item.key).unlink(missing_ok=True)
                        if item.playback:path_for(item.playback).unlink(missing_ok=True)
                        if item.thumb:path_for(item.thumb).unlink(missing_ok=True)
                        item.delete()
                    LoginAttempt.objects.filter(started__lt=now-timedelta(days=1)).delete()
            except Exception as e:self.stderr.write(f'Worker: {e}')
            if options['once']:break
            time.sleep(0.5)
