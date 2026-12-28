import fcntl
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from core.models import Media
from core.services import storage_ready

class Command(BaseCommand):
    help='Queue existing MOV and failed video/Short uploads for automatic preparation. Run with mediaworker stopped.'
    def add_arguments(self, parser):
        parser.add_argument('--all',action='store_true',help='Also check all existing ready videos, including MP4 files with invalid metadata.')
    def handle(self,*args,**options):
        with open(settings.BASE_DIR/'.worker.lock','a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise CommandError('Stop mediaworker before queuing repairs.')
            storage_ready()
            rows=Media.objects.filter(kind__in=['video','short'],deleted__isnull=True,owner__is_active=True).exclude(status='processing')
            if not options['all']:
                from django.db.models import Q
                rows=rows.filter(Q(filename__iendswith='.mov')|Q(status='failed'))
            count=rows.update(status='queued',attempts=0,error='')
            self.stdout.write(f'Queued {count} videos. Restart mediaworker; existing links and sharing settings are preserved.')
