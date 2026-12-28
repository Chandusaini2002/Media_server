from django.core.management.base import BaseCommand, CommandError
from core.services import storage_ready
class Command(BaseCommand):
    def handle(self,*args,**options):
        try:self.stdout.write(str(storage_ready()))
        except OSError as e:raise CommandError(str(e))
