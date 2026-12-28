from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
import os
class Command(BaseCommand):
    help='Initialize the intended media volume; never called automatically at startup.'
    def handle(self,*args,**options):
        root=settings.STORAGE_ROOT
        if settings.REQUIRE_MOUNT and not os.path.ismount(root):raise CommandError('Mount the media drive at STORAGE_ROOT first.')
        root.mkdir(parents=True,exist_ok=True)
        (root/settings.STORAGE_MARKER).touch();(root/'tmp').mkdir(exist_ok=True)
        self.stdout.write(self.style.SUCCESS(f'Initialized {root}'))
