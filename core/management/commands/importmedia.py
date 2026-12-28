import shutil, uuid
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from core.models import User, Media
from core.services import path_for, storage_ready, usage, DERIVED_RESERVE
from core.views import EXTENSIONS
class Command(BaseCommand):
    help='Copy existing media into a user library, privately. Originals are untouched.'
    def add_arguments(self,p):
        p.add_argument('source');p.add_argument('--username',required=True)
        p.add_argument('--kind',choices=list(EXTENSIONS),required=True)
        p.add_argument('--recursive',action='store_true')
    def handle(self,*args,**o):
        storage_ready();source=Path(o['source']).resolve()
        if not source.exists():raise CommandError('Source does not exist.')
        try:user=User.objects.get(username__iexact=o['username'],is_active=True)
        except User.DoesNotExist:raise CommandError('Active user not found.')
        root=storage_ready()
        if source.is_relative_to(root):raise CommandError('Import from outside managed storage to avoid duplicates.')
        files=[source] if source.is_file() else (source.rglob('*') if o['recursive'] else source.glob('*'))
        for p in files:
            if p.is_symlink() or not p.is_file() or p.suffix.lower() not in EXTENSIONS[o['kind']]:continue
            size=p.stat().st_size;mid=uuid.uuid4();key=f'users/{user.pk}/originals/{mid}{p.suffix.lower()}'
            target=path_for(key);target.parent.mkdir(parents=True,exist_ok=True)
            with transaction.atomic():
                if usage(user)+size+DERIVED_RESERVE>user.quota:raise CommandError('Quota exceeded; remaining files were not imported.')
                if shutil.disk_usage(root).free<size+64*1024**2:raise CommandError('Drive full.')
                # Reserve quota with the pending record before the potentially slow copy.
                m=Media.objects.create(id=mid,owner=user,filename=p.name[:240],title=p.stem[:200],kind=o['kind'],key=key,size=size,status='importing')
            try:
                shutil.copyfile(p,target)
                m.status='queued';m.save(update_fields=['status'])
            except Exception:
                target.unlink(missing_ok=True);m.delete();raise
            self.stdout.write(f'Imported privately: {p.name}')
