import sqlite3
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
class Command(BaseCommand):
    help='Create a consistent SQLite snapshot using its online backup API.'
    def add_arguments(self,p):p.add_argument('destination')
    def handle(self,*args,**o):
        dest=Path(o['destination']).resolve();source=Path(settings.DATABASES['default']['NAME']).resolve()
        if dest==source or dest.exists():raise CommandError('Choose a new destination filename.')
        dest.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(source) as src,sqlite3.connect(dest) as dst:src.backup(dst)
        self.stdout.write(f'Database snapshot saved to {dest}')
