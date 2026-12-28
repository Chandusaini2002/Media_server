import io, json, tempfile, uuid
from pathlib import Path
from unittest.mock import patch
from django.test import TestCase, Client, override_settings
from django.core.management import call_command
from django.db import IntegrityError, transaction
from PIL import Image
from .models import User, Media, Folder, Upload, Playlist, PlaylistItem, Favorite, SiteSettings
from .services import probe, usage, DERIVED_RESERVE

class MediaServerTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.override=override_settings(STORAGE_ROOT=self.root,REQUIRE_MOUNT=False,USE_X_ACCEL=False)
        self.override.enable();(self.root/'.mediaserver-volume').touch();(self.root/'tmp').mkdir()
        self.a=User.objects.create_user('alice',password='Difficult-test-pass-428!')
        self.b=User.objects.create_user('bob',password='Difficult-test-pass-529!')
        self.client.force_login(self.a)
    def tearDown(self):self.override.disable();self.temp.cleanup()
    def media(self,owner=None,public=False,kind='video',status='ready'):
        mid=uuid.uuid4();key=f'users/{(owner or self.a).pk}/originals/{mid}.mp4';p=self.root/key;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'0123456789')
        thumb=f'users/{(owner or self.a).pk}/derived/{mid}.jpg';t=self.root/thumb;t.parent.mkdir(parents=True,exist_ok=True);t.write_bytes(b'thumbnail')
        return Media.objects.create(id=mid,owner=owner or self.a,title='Private mountain video',filename='trip.mp4',key=key,thumb=thumb,size=10,kind=kind,status=status,public=public)
    def post_json(self,url,data):return self.client.post(url,json.dumps(data),content_type='application/json')
    def test_all_pages_render_for_visitor_and_user(self):
        m=self.media(public=True)
        for path in ['/','/videos/','/shorts/','/music/','/library/','/trash/','/favorites/','/history/','/playlists/','/photos/','/upload/','/settings/',f'/media/{m.pk}/','/creator/alice/']:
            with self.subTest(path=path):self.assertEqual(self.client.get(path).status_code,200)
        self.client.logout()
        for path in ['/','/videos/','/shorts/','/music/','/login/','/signup/']:
            with self.subTest(guest=path):self.assertEqual(self.client.get(path).status_code,200)
    def test_private_urls_deny_other_user_and_visitor(self):
        m=self.media()
        for user in [self.b,None]:
            self.client.force_login(user) if user else self.client.logout()
            for suffix in ['', 'file/','thumbnail/']:
                self.assertEqual(self.client.get(f'/media/{m.pk}/{suffix}').status_code,404)
        self.client.force_login(self.a);self.assertEqual(self.client.get(f'/media/{m.pk}/file/').status_code,200)
    def test_public_playback_and_unpublish(self):
        for kind in ['video','short','music']:
            m=self.media(public=True,kind=kind);guest=Client()
            self.assertEqual(guest.get(f'/media/{m.pk}/file/').status_code,200)
            self.client.post(f'/media/{m.pk}/action/',{'action':'unpublish'})
            self.assertEqual(guest.get(f'/media/{m.pk}/file/').status_code,404)
    def test_upload_requires_login(self):
        self.client.logout();self.assertEqual(self.post_json('/api/uploads/start/',{}).status_code,302)
        self.assertEqual(self.client.get('/upload/').status_code,302)
    def test_range_and_suffix_and_invalid(self):
        m=self.media()
        for value,expected in [('bytes=2-5',b'2345'),('bytes=-3',b'789'),('bytes=8-',b'89')]:
            response=self.client.get(f'/media/{m.pk}/file/',HTTP_RANGE=value)
            self.assertEqual(response.status_code,206);self.assertEqual(b''.join(response.streaming_content),expected)
        for value in ['bytes=50-','bytes=5-2','bytes=-0','bytes=1-2,4-5']:
            self.assertEqual(self.client.get(f'/media/{m.pk}/file/',HTTP_RANGE=value).status_code,416)
    def test_nginx_handoff_is_authorized(self):
        m=self.media()
        with override_settings(USE_X_ACCEL=True):
            response=self.client.get(f'/media/{m.pk}/file/')
            self.assertEqual(response['X-Accel-Redirect'],'/_protected/'+m.key)
            self.client.force_login(self.b);self.assertEqual(self.client.get(f'/media/{m.pk}/file/').status_code,404)
    def test_rename_preserves_storage_and_extension(self):
        m=self.media();key=m.key
        self.client.post(f'/media/{m.pk}/action/',{'action':'rename','name':'holiday.mp4'})
        m.refresh_from_db();self.assertEqual(m.filename,'holiday.mp4');self.assertEqual(m.key,key)
        self.client.post(f'/media/{m.pk}/action/',{'action':'rename','name':'holiday.html'})
        m.refresh_from_db();self.assertEqual(m.filename,'holiday.mp4')
        self.client.force_login(self.b);self.assertEqual(self.client.post(f'/media/{m.pk}/action/',{'action':'rename','name':'stolen.mp4'}).status_code,404)
    def test_publish_does_not_expose_sibling(self):
        m=self.media();sibling=self.media();self.client.post(f'/media/{m.pk}/action/',{'action':'publish'})
        guest=Client();self.assertEqual(guest.get(f'/media/{m.pk}/file/').status_code,200);self.assertEqual(guest.get(f'/media/{sibling.pk}/file/').status_code,404)
    def test_folder_ownership_and_cycles(self):
        f=Folder.objects.create(owner=self.a,name='Parent');child=Folder.objects.create(owner=self.a,name='Child',parent=f);other=Folder.objects.create(owner=self.b,name='Other')
        self.client.post('/folders/action/',{'id':f.pk,'action':'move','parent':child.pk});f.refresh_from_db();self.assertIsNone(f.parent)
        m=self.media();self.assertEqual(self.client.post(f'/media/{m.pk}/action/',{'action':'move','folder':other.pk}).status_code,404)
        self.assertEqual(self.client.get('/library/?folder='+str(other.pk)).status_code,404)
    def test_trash_restore_private_and_quota(self):
        m=self.media(public=True);before=usage(self.a)
        self.client.post(f'/media/{m.pk}/action/',{'action':'trash','password':'Difficult-test-pass-428!'});self.assertEqual(usage(self.a),before)
        self.assertEqual(self.client.get(f'/media/{m.pk}/file/').status_code,404)
        self.client.post(f'/media/{m.pk}/action/',{'action':'restore'});m.refresh_from_db();self.assertFalse(m.public);self.assertIsNone(m.deleted)
    def test_case_insensitive_unique_user(self):
        with self.assertRaises(IntegrityError),transaction.atomic():User.objects.create_user('ALICE')
    def test_suspension_hides_public_and_invalidates_session(self):
        m=self.media(public=True);self.a.is_active=False;self.a.save()
        self.assertEqual(Client().get(f'/media/{m.pk}/file/').status_code,404)
        self.assertEqual(self.client.get('/upload/').status_code,302)
    def test_quota_reservations_and_global_slots(self):
        self.a.quota=2*DERIVED_RESERVE+10;self.a.save()
        r=self.post_json('/api/uploads/start/',{'name':'a.mp4','size':8,'kind':'video'});self.assertEqual(r.status_code,200)
        r=self.post_json('/api/uploads/start/',{'name':'b.mp4','size':8,'kind':'video'});self.assertEqual(r.status_code,400)
        self.a.quota=100*1024**3;self.a.save()
        self.assertEqual(self.post_json('/api/uploads/start/',{'name':'b.mp4','size':8,'kind':'video'}).status_code,200)
        self.assertEqual(self.post_json('/api/uploads/start/',{'name':'c.mp4','size':8,'kind':'video'}).status_code,429)
        with override_settings(UPLOAD_LIMIT=2):
            self.client.force_login(self.b);self.assertEqual(self.post_json('/api/uploads/start/',{'name':'c.mp4','size':8,'kind':'video'}).status_code,429)
    def test_chunk_upload_photo_processes_private(self):
        out=io.BytesIO();Image.new('RGB',(30,20),'blue').save(out,'PNG');data=out.getvalue()
        r=self.post_json('/api/uploads/start/',{'name':'blue.png','size':len(data),'kind':'photo'});self.assertEqual(r.status_code,200);uid=r.json()['id']
        url=f'/api/uploads/{uid}/chunk/'
        self.assertEqual(self.client.post(url+'?offset=0',data,content_type='application/octet-stream').status_code,200)
        self.assertEqual(self.client.post(url+'?offset=0',data,content_type='application/octet-stream').status_code,409)
        r=self.post_json(f'/api/uploads/{uid}/finish/',{});self.assertEqual(r.status_code,200)
        m=Media.objects.get(pk=uid);self.assertFalse(m.public);self.assertEqual(m.status,'queued')
        probe(m);m.refresh_from_db();self.assertEqual(m.status,'ready');self.assertTrue(m.thumb)
        self.assertEqual(Client().get(f'/media/{m.pk}/thumbnail/').status_code,404)
    def test_path_traversal_and_missing_drive(self):
        for name in ['../test.mp4','folder/test.mp4','folder\\test.mp4']:
            self.assertEqual(self.post_json('/api/uploads/start/',{'name':name,'size':10,'kind':'video'}).status_code,400)
        (self.root/'.mediaserver-volume').unlink()
        self.assertEqual(self.post_json('/api/uploads/start/',{'name':'test.mp4','size':10,'kind':'video'}).status_code,503)
    def test_invalid_media_rejected_by_worker(self):
        m=self.media(status='queued')
        for _ in range(3):call_command('mediaworker',once=True,stdout=io.StringIO(),stderr=io.StringIO())
        m.refresh_from_db();self.assertEqual(m.status,'failed');self.assertFalse(m.public)
    def test_playlist_cannot_bypass_privacy(self):
        m=self.media(public=True);p=Playlist.objects.create(owner=self.b,name='Saved');PlaylistItem.objects.create(playlist=p,media=m)
        m.public=False;m.save();self.client.force_login(self.b)
        response=self.client.get('/playlists/?playlist='+str(p.pk));self.assertNotContains(response,m.title)
        self.assertEqual(self.client.get(f'/media/{m.pk}/file/').status_code,404)
    def test_csrf_required(self):
        client=Client(enforce_csrf_checks=True);client.force_login(self.a)
        self.assertEqual(client.post('/api/uploads/start/',{},content_type='application/json').status_code,403)
        self.assertEqual(client.post('/logout/').status_code,403)
    def test_registration_closed(self):
        SiteSettings.objects.create(pk=1,registration_open=False)
        self.assertContains(self.client.get('/signup/'),'Registration is closed')
    def test_bad_progress_rejected(self):
        m=self.media()
        for value in [-1,'nan','inf']:
            self.assertEqual(self.post_json(f'/media/{m.pk}/progress/',{'seconds':value}).status_code,400)

    def test_video_progress_saved_and_returned_for_resume(self):
        m=self.media(public=True,kind='video')
        m.duration=1200;m.save(update_fields=['duration'])
        res=self.post_json(f'/media/{m.pk}/progress/',{'seconds':755})
        self.assertEqual(res.status_code,200)
        detail_res=self.client.get(f'/media/{m.pk}/')
        self.assertEqual(detail_res.context['position'],755)
        self.assertGreater(detail_res.context['position_updated'],0)
        self.assertContains(detail_res,'data-position="755.0"')
        videos_res=self.client.get('/videos/')
        payload=json.loads(videos_res.context['server_videos_json'])
        entry=next(item for item in payload if item['pk']==str(m.pk))
        self.assertEqual(entry['position'],755.0)
        self.assertGreater(entry['position_updated'],0)
        # Other users do not receive Alice's saved position.
        other=Client()
        other_res=other.get('/videos/')
        other_entry=next(item for item in json.loads(other_res.context['server_videos_json']) if item['pk']==str(m.pk))
        self.assertEqual(other_entry['position'],0.0)
        # Resetting to 0 (finished video) persists cleanly.
        self.assertEqual(self.post_json(f'/media/{m.pk}/progress/',{'seconds':0}).status_code,200)
        self.assertEqual(self.client.get(f'/media/{m.pk}/').context['position'],0)

    def test_settings_trash_section_isolated_and_redirects_back(self):
        from django.utils import timezone
        trashed=self.media(public=False)
        trashed.deleted=timezone.now();trashed.save(update_fields=['deleted'])
        other_trashed=self.media(owner=self.b,public=False)
        other_trashed.deleted=timezone.now();other_trashed.save(update_fields=['deleted'])
        res=self.client.get('/settings/')
        self.assertEqual(res.status_code,200)
        self.assertEqual(res.context['trash_count'],1)
        self.assertEqual([m.pk for m in res.context['trash_items']],[trashed.pk])
        self.assertContains(res,'data-stg-tab="trash"')
        self.assertContains(res,'data-stg-panel="trash"')
        # Restoring from Settings -> Trash returns to /settings/#trash
        restore_res=self.client.post(f'/media/{trashed.pk}/action/',{'action':'restore','return_to':'settings-trash'})
        self.assertRedirects(restore_res,'/settings/#trash',fetch_redirect_response=False)
        trashed.refresh_from_db();self.assertIsNone(trashed.deleted);self.assertFalse(trashed.public)
        # Re-trash and permanently delete from Settings -> Trash
        trashed.deleted=timezone.now();trashed.save(update_fields=['deleted'])
        del_res=self.client.post(f'/media/{trashed.pk}/action/',{'action':'delete','password':'Difficult-test-pass-428!','return_to':'settings-trash'})
        self.assertRedirects(del_res,'/settings/#trash',fetch_redirect_response=False)
        self.assertFalse(Media.objects.filter(pk=trashed.pk).exists())

    def test_settings_favorites_and_history_sections(self):
        from .models import Progress
        fav=self.media(public=True,kind='video')
        hist=self.media(public=True,kind='video')
        Favorite.objects.create(user=self.a,media=fav)
        Progress.objects.create(user=self.a,media=hist,seconds=95)
        res=self.client.get('/settings/')
        self.assertEqual(res.status_code,200)
        self.assertEqual(res.context['favorites_count'],1)
        self.assertEqual([m.pk for m in res.context['favorites_items']],[fav.pk])
        self.assertEqual(res.context['history_count'],1)
        self.assertEqual([h.media_id for h in res.context['history_items']],[hist.pk])
        self.assertContains(res,'data-stg-tab="favorites"')
        self.assertContains(res,'data-stg-tab="history"')
        self.assertContains(res,'Saved at 95s')
        # Sidebar no longer contains Favorites, History, or Logout links/forms.
        html=res.content.decode()
        sidebar=html[html.index('<aside id="sidebar">'):html.index('</aside>')]
        self.assertNotIn('/favorites/',sidebar)
        self.assertNotIn('/history/',sidebar)
        self.assertNotIn('/logout/',sidebar)

    def test_server_hardware_endpoint_and_settings_tab(self):
        self.client.logout()
        self.assertEqual(self.client.get('/api/server/hardware/').status_code,302)
        self.client.force_login(self.a)
        res=self.client.get('/api/server/hardware/')
        self.assertEqual(res.status_code,200)
        data=res.json()
        for key in ('platform','cpu_pct','cpu_freq_ghz','cpu_model','cores','load','temp_c','mem_total','mem_used','mem_pct','disk_total','disk_used','disk_free','disk_pct','uptime_sec'):
            self.assertIn(key,data)
        self.assertGreaterEqual(data['cores'],1)
        self.assertGreater(data['disk_total'],0)
        # Admin-only fields stay excluded from the general hardware endpoint.
        self.assertNotIn('services',data)
        self.assertNotIn('hotspot',data)
        self.assertNotIn('media_counts',data)
        settings_res=self.client.get('/settings/')
        self.assertContains(settings_res,'data-stg-tab="server"')
        self.assertContains(settings_res,'data-stg-panel="server"')
    def test_login_throttle(self):
        self.client.logout()
        for _ in range(15):self.client.post('/login/',{'username':'alice','password':'wrong'})
        self.assertEqual(self.client.post('/login/',{'username':'alice','password':'wrong'}).status_code,429)

    def test_worker_never_overwrites_visibility_changed_during_processing(self):
        out=io.BytesIO();Image.new('RGB',(20,20),'red').save(out,'PNG')
        m=self.media(kind='photo',status='processing');(self.root/m.key).write_bytes(out.getvalue())
        stale=Media.objects.get(pk=m.pk)
        from django.utils import timezone
        Media.objects.filter(pk=m.pk).update(deleted=timezone.now())
        probe(stale);m.refresh_from_db();self.assertIsNotNone(m.deleted)
        self.assertEqual(Client().get(f'/media/{m.pk}/file/').status_code,404)

    def test_signup_login_redirect_is_safe(self):
        self.client.logout()
        response=self.client.post('/login/',{'username':'alice','password':'Difficult-test-pass-428!','next':'https://evil.example/'})
        self.assertEqual(response.url,'/library/')
        self.client.logout()
        response=self.client.post('/login/',{'username':'alice','password':'Difficult-test-pass-428!','next':'/upload/'})
        self.assertEqual(response.url,'/upload/')

    def test_public_avatar_does_not_publish_private_photo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        m=self.media(kind='photo');out=io.BytesIO();Image.new('RGB',(32,32),'red').save(out,'PNG')
        response=self.client.post('/settings/avatar/',{'avatar':SimpleUploadedFile('avatar.png',out.getvalue(),content_type='image/png')})
        self.assertEqual(response.status_code,302)
        self.assertEqual(Client().get('/avatar/alice/').status_code,200)
        self.assertEqual(Client().get(f'/media/{m.pk}/file/').status_code,404)

    def test_upload_session_isolation(self):
        response=self.post_json('/api/uploads/start/',{'name':'trip.mp4','size':10,'kind':'video'});uid=response.json()['id']
        self.client.force_login(self.b)
        self.assertEqual(self.client.post(f'/api/uploads/{uid}/chunk/?offset=0',b'0123456789',content_type='application/octet-stream').status_code,404)
        self.assertEqual(self.post_json(f'/api/uploads/{uid}/cancel/',{}).status_code,404)
        self.assertEqual(self.post_json(f'/api/uploads/{uid}/finish/',{}).status_code,404)

    def test_actual_video_and_music_metadata_processing(self):
        import subprocess
        m=self.media(status='queued')
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=c=blue:s=160x120:d=0.3','-c:v','mpeg4',str(self.root/m.key)],check=True,capture_output=True)
        probe(m);m.refresh_from_db();self.assertEqual(m.status,'ready');self.assertEqual(m.width,160);self.assertTrue((self.root/m.thumb).exists())
        music=self.media(kind='music',status='queued');music.key=music.key.replace('.mp4','.mp3');music.filename='tone.mp3';music.save()
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=0.3',str(self.root/music.key)],check=True,capture_output=True)
        probe(music);music.refresh_from_db();self.assertEqual(music.status,'ready');self.assertGreater(music.duration,0)

    def test_search_suggestions_scopes_and_one_character(self):
        mine=self.media();other=self.media(owner=self.b);published=self.media(owner=self.b,public=True)
        pending=self.media(public=True,status='queued');trashed=self.media(public=True)
        from django.utils import timezone
        trashed.deleted=timezone.now();trashed.save()
        def ids(client,scope):return {r['url'].split('/')[2] for r in client.get('/api/search/',{'q':'m','scope':scope}).json()['results']}
        self.assertEqual(ids(Client(),'public'),{str(published.pk)})
        self.assertEqual(ids(self.client,'public'),{str(published.pk)})
        self.assertEqual(ids(self.client,'owner'),{str(mine.pk),str(pending.pk)})
        self.assertEqual(Client().get('/api/search/?q=m&scope=owner').status_code,401)
        self.assertEqual(self.client.get('/api/search/?q=&scope=public').json()['results'],[])
        self.assertEqual(self.client.get('/api/search/?q=m&scope=invalid').status_code,400)
        self.b.is_active=False;self.b.save()
        self.assertEqual(ids(Client(),'public'),set())

    def test_destructive_actions_require_password(self):
        m=self.media(public=True);url=f'/media/{m.pk}/action/'
        for password in ['', 'incorrect']:
            self.client.post(url,{'action':'trash','password':password})
            m.refresh_from_db();self.assertIsNone(m.deleted);self.assertTrue(m.public)
        self.client.post(url,{'action':'trash','password':'Difficult-test-pass-428!'})
        m.refresh_from_db();self.assertIsNotNone(m.deleted);self.assertFalse(m.public)
        self.client.post(url,{'action':'delete','password':'wrong'})
        self.assertTrue(Media.objects.filter(pk=m.pk).exists());self.assertTrue((self.root/m.key).exists())
        self.client.force_login(self.b)
        self.assertEqual(self.client.post(url,{'action':'delete','password':'Difficult-test-pass-529!'}).status_code,404)
        self.client.force_login(self.a)
        self.client.post(url,{'action':'delete','password':'Difficult-test-pass-428!'})
        self.assertFalse(Media.objects.filter(pk=m.pk).exists());self.assertFalse((self.root/m.key).exists())

    def test_destructive_password_attempts_throttled(self):
        m=self.media();url=f'/media/{m.pk}/action/'
        for _ in range(5):self.client.post(url,{'action':'trash','password':'wrong'})
        response=self.client.post(url,{'action':'trash','password':'Difficult-test-pass-428!'},follow=True)
        self.assertContains(response,'Too many password attempts')
        m.refresh_from_db();self.assertIsNone(m.deleted)

    def test_random_feed_pagination_is_stable_and_private_safe(self):
        public=[self.media(public=True) for _ in range(27)];self.media()
        def page(seed,number):return self.client.get('/',{'seed':seed,'page':number}).context['page']
        seed='a'*32
        first=[m.pk for m in page(seed,1)];second=[m.pk for m in page(seed,2)]
        self.assertEqual(first,[m.pk for m in page(seed,1)])
        self.assertFalse(set(first)&set(second));self.assertEqual(set(first+second),{m.pk for m in public})
        self.assertNotEqual(first,[m.pk for m in page('b'*32,1)])

    def test_home_and_library_include_scroll_sentinel_without_pagination(self):
        items=[self.media(public=True) for _ in range(25)]
        for _ in range(13):self.media(public=True,kind='short')
        for item in items:Favorite.objects.create(user=self.a,media=item)
        for path in ('/','/library/','/favorites/'):
            response=self.client.get(path)
            first_item=response.context['page'][0]
            self.assertContains(response,'id="feedSentinel"')
            self.assertContains(response,'data-has-next="true"')
            self.assertContains(response,f'data-media-id="{first_item.pk}"')
            self.assertNotContains(response,'class="pagination"')

    def test_explore_context_next_video_only_public_ready_video(self):
        current=self.media(public=True);next_item=self.media(public=True)
        self.media();self.media(public=True,kind='short');self.media(public=True,status='queued')
        response=self.client.get(f'/media/{current.pk}/?explore=1')
        self.assertEqual(response.context['next_item'],next_item)
        self.assertIsNone(self.client.get(f'/media/{current.pk}/').context['next_item'])
        next_item.public=False;next_item.save()
        self.assertIsNone(self.client.get(f'/media/{current.pk}/?explore=1').context['next_item'])

    def test_search_form_targets_owner_library(self):
        self.assertContains(self.client.get('/library/'),'data-search-scope="owner" action="/library/"')
        self.assertContains(self.client.get('/'),'data-search-scope="public" action="/"')

    def test_library_private_type_filters_preserve_ownership(self):
        private=self.media(kind='short');self.media(public=True,kind='short');self.media();self.media(owner=self.b,kind='short')
        response=self.client.get('/library/',{'visibility':'private','kind':'short'})
        self.assertEqual(list(response.context['page']),[private])
        self.assertContains(response,'name="visibility" value="private"')

    def test_detail_video_context_excludes_unavailable_and_current(self):
        current=self.media(public=True);suggestion=self.media(owner=self.b,public=True)
        self.media();self.media(public=True,status='queued');self.media(public=True,kind='short')
        response=Client().get(f'/media/{current.pk}/')
        self.assertEqual(response.context['recommendations'],[suggestion])
        self.assertContains(response,'id="watchVideo"')

    def test_shorts_random_pages_and_no_native_controls(self):
        shorts=[self.media(public=True,kind='short') for _ in range(15)]
        first=self.client.get('/shorts/',{'seed':'a'*32})
        second=self.client.get('/shorts/',{'seed':'a'*32,'page':2})
        ids=[m.pk for m in first.context['page']]+[m.pk for m in second.context['page']]
        self.assertEqual(set(ids),{m.pk for m in shorts});self.assertEqual(len(ids),15)
        self.assertNotContains(first,'loop controls')
        self.assertContains(first,'Unmute all Shorts')

    def test_private_sharing_grant_revoke_all_file_routes(self):
        from .models import MediaShare
        third=User.objects.create_user('third',password='Example-pass-842!')
        for kind in ['video','short']:
            m=self.media(kind=kind)
            self.client.force_login(self.a)
            response=self.client.post(f'/media/{m.pk}/share/',{'action':'grant','username':'BOB'})
            self.assertEqual(response.status_code,302)
            share=MediaShare.objects.get(media=m,recipient=self.b)
            for user,expected in [(self.b,200),(third,404),(None,404)]:
                c=Client()
                if user:c.force_login(user)
                for suffix in ['', 'file/', 'thumbnail/', 'file/?download=1']:
                    self.assertEqual(c.get(f'/media/{m.pk}/{suffix}').status_code,expected)
            self.client.post(f'/media/{m.pk}/share/',{'action':'deny','share':share.pk})
            c=Client();c.force_login(self.b)
            for suffix in ['', 'file/', 'thumbnail/', 'file/?download=1']:
                self.assertEqual(c.get(f'/media/{m.pk}/{suffix}').status_code,404)
            self.client.post(f'/media/{m.pk}/share/',{'action':'access','share':share.pk})
            self.assertEqual(c.get(f'/media/{m.pk}/file/').status_code,200)

    def test_only_owner_can_manage_shares_and_exact_target(self):
        from .models import MediaShare
        m=self.media();other=self.media()
        self.client.post(f'/media/{m.pk}/share/',{'action':'grant','username':'bob'})
        share=MediaShare.objects.get(media=m)
        self.assertEqual(self.client.post(f'/media/{other.pk}/share/',{'action':'deny','share':share.pk}).status_code,404)
        self.client.force_login(self.b)
        self.assertEqual(self.client.post(f'/media/{m.pk}/share/',{'action':'deny','share':share.pk}).status_code,404)
        self.assertEqual(self.client.get(f'/library/shared/?media={m.pk}').status_code,404)
        for action in ['rename','publish','trash']:
            self.assertEqual(self.client.post(f'/media/{m.pk}/action/',{'action':action}).status_code,404)
        self.assertEqual(self.client.get(f'/media/{m.pk}/share/').status_code,405)
        c=Client(enforce_csrf_checks=True);c.force_login(self.a)
        self.assertEqual(c.post(f'/media/{m.pk}/share/',{'action':'grant','username':'bob'}).status_code,403)

    def test_private_shorts_feed_isolated_and_shared_page(self):
        from .models import MediaShare
        own=self.media(kind='short');shared=self.media(owner=self.b,kind='short')
        MediaShare.objects.create(media=shared,recipient=self.a)
        self.media(owner=self.b,kind='short');public=self.media(public=True,kind='short')
        self.media(kind='short',status='queued')
        response=self.client.get('/shorts/?visibility=private')
        self.assertEqual({m.pk for m in response.context['page']},{own.pk,shared.pk})
        self.assertContains(response,'short-progress')
        response=self.client.get('/shorts/')
        self.assertEqual({m.pk for m in response.context['page']},{public.pk})
        self.assertContains(self.client.get('/library/shared/'),str(shared.pk))
        self.client.force_login(self.b)
        self.assertContains(self.client.get('/library/shared/'),'@alice')
        self.assertContains(self.client.get('/library/'),'Private shared')
        self.assertEqual(Client().get('/shorts/?visibility=private').status_code,302)
        self.assertEqual(Client().get('/library/shared/').status_code,302)

    def test_shared_media_hidden_on_suspend_trash_restore(self):
        from .models import MediaShare
        m=self.media(kind='short');share=MediaShare.objects.create(media=m,recipient=self.b)
        c=Client();c.force_login(self.b)
        self.a.is_active=False;self.a.save()
        self.assertEqual(c.get(f'/media/{m.pk}/file/').status_code,404)
        self.a.is_active=True;self.a.save()
        self.client.post(f'/media/{m.pk}/action/',{'action':'trash','password':'Difficult-test-pass-428!'})
        share.refresh_from_db();self.assertFalse(share.enabled)
        self.client.post(f'/media/{m.pk}/action/',{'action':'restore'})
        self.assertEqual(c.get(f'/media/{m.pk}/file/').status_code,404)

    def test_private_shares_do_not_enter_public_search_or_recommendations(self):
        from .models import MediaShare
        public=self.media(public=True);private=self.media(owner=self.b)
        MediaShare.objects.create(media=private,recipient=self.a)
        private.title='Secret sharing title';private.save()
        self.assertEqual(self.client.get('/api/search/?scope=public&q=Secret').json()['results'],[])
        self.assertEqual(self.client.get(f'/media/{public.pk}/').context['recommendations'],[])
        self.assertEqual(self.client.get(f'/media/{private.pk}/').context['recommendations'],[])

    def test_share_validation(self):
        from .models import MediaShare
        for kind,status,public in [('music','ready',False),('photo','ready',False),('video','queued',False),('short','ready',True)]:
            m=self.media(kind=kind,status=status,public=public)
            self.client.post(f'/media/{m.pk}/share/',{'action':'grant','username':'bob'})
            self.assertFalse(MediaShare.objects.filter(media=m).exists())
        m=self.media()
        for name in ['alice','missing-user','']:
            self.client.post(f'/media/{m.pk}/share/',{'action':'grant','username':name})
        self.assertFalse(MediaShare.objects.filter(media=m).exists())

    def test_video_thumbnail_timestamp_and_actual_frame(self):
        import subprocess
        from .services import thumbnail_time, video_thumbnail
        m=self.media()
        m.duration=62
        self.assertEqual(thumbnail_time(m),60)
        source=self.root/m.key;target=self.root/m.thumb
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=c=red:s=160x120:r=1:d=62','-vf',"drawbox=color=blue:t=fill:enable='gte(t,60)'",'-c:v','mpeg4','-g','1',str(source)],check=True)
        video_thumbnail(m,source,target)
        with Image.open(target) as im:
            r,g,b=im.convert('RGB').getpixel((20,20))
            self.assertGreater(b,r)
        m.duration=60;self.assertEqual(thumbnail_time(m),30)
        m.duration=10;self.assertEqual(thumbnail_time(m),5)
        m.kind='short';self.assertEqual(thumbnail_time(m),0)

    def test_thumbnail_refresh_keeps_original_and_visibility(self):
        import subprocess
        from .services import video_thumbnail
        m=self.media(public=True);original=(self.root/m.key).read_bytes()
        def render(media,source,target):target.write_bytes(b'new thumbnail')
        with patch('core.management.commands.refresh_video_thumbnails.video_thumbnail',side_effect=render):
            call_command('refresh_video_thumbnails',stdout=io.StringIO())
        m.refresh_from_db()
        self.assertEqual((self.root/m.key).read_bytes(),original)
        self.assertTrue(m.public);self.assertEqual(m.status,'ready')
        self.assertEqual(m.derived_size,len(b'new thumbnail'))
        before=(self.root/m.thumb).read_bytes()
        with patch('core.services.subprocess.run',side_effect=subprocess.CalledProcessError(1,'ffmpeg')):
            with self.assertRaises(subprocess.CalledProcessError):video_thumbnail(m,self.root/m.key,self.root/m.thumb)
        self.assertEqual((self.root/m.thumb).read_bytes(),before)

class VideoPreparationTests(TestCase):
    setUp = MediaServerTests.setUp
    tearDown = MediaServerTests.tearDown
    media = MediaServerTests.media
    post_json = MediaServerTests.post_json
    def test_mov_direct_playback_download_and_permissions(self):
        import subprocess
        m=self.media(status='queued');original=self.root/m.key
        mov=original.with_suffix('.mov');original.unlink()
        m.key=str(mov.relative_to(self.root));m.filename='phone.mov';m.save()
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=blue:s=160x120:d=1','-c:v','libx264','-bsf:v','h264_metadata=colour_primaries=3:transfer_characteristics=3:matrix_coefficients=3',str(mov)],check=True)
        before=mov.read_bytes()
        probe(m);m.refresh_from_db()
        self.assertEqual(m.status,'ready');self.assertFalse(m.playback)
        self.assertEqual(mov.read_bytes(),before)
        self.assertEqual(m.derived_size,(self.root/m.thumb).stat().st_size)
        response=self.client.get(f'/media/{m.pk}/file/',HTTP_RANGE='bytes=0-9')
        self.assertEqual(response.status_code,206);self.assertEqual(response['Content-Type'],m.mime)
        self.assertEqual(b''.join(response.streaming_content),before[:10])
        response=self.client.get(f'/media/{m.pk}/file/?download=1')
        self.assertEqual(b''.join(response.streaming_content),before)
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(f'/media/{m.pk}/file/').status_code,404)
        self.client.force_login(self.a)
        self.client.post(f'/media/{m.pk}/action/',{'action':'trash','password':'Difficult-test-pass-428!'})
        self.client.post(f'/media/{m.pk}/action/',{'action':'delete','password':'Difficult-test-pass-428!'})
        self.assertFalse(mov.exists())

    def test_direct_video_preparation_keeps_original_without_transcode_quota(self):
        from core.video_prepare import prepare_video
        m=self.media(status='queued')
        source=self.root/m.key
        original=source.read_bytes()
        self.a.quota=1;self.a.save()
        self.assertEqual(prepare_video(m,source,{'codec_name':'hevc'},[]),source)
        self.assertEqual(source.read_bytes(),original)
        self.assertFalse(m.playback)

    def test_hevc_mov_is_preserved_for_direct_playback(self):
        import subprocess
        from core.video_prepare import inspect_video
        m=self.media(status='queued');source=self.root/m.key
        m.filename='hevc.mov';m.save()
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=green:s=160x120:d=1','-c:v','libx265','-x265-params','pools=1:frame-threads=1:log-level=error',str(source)],check=True,capture_output=True)
        original=source.read_bytes();probe(m);m.refresh_from_db()
        output=inspect_video(source)
        self.assertEqual(output['codec_name'],'hevc')
        self.assertFalse(m.playback)
        self.assertEqual(source.read_bytes(),original)


    def test_app_and_file_upload_publish_and_device_download(self):
        apk_bytes = b'PK\x03\x04fake-android-app-binary'
        r = self.post_json('/api/uploads/start/', {'name': 'xyz_launcher.apk', 'size': len(apk_bytes), 'kind': 'app'})
        self.assertEqual(r.status_code, 200)
        uid = r.json()['id']
        self.assertEqual(self.client.post(f'/api/uploads/{uid}/chunk/?offset=0', apk_bytes, content_type='application/octet-stream').status_code, 200)
        finish = self.post_json(f'/api/uploads/{uid}/finish/', {'public': True})
        self.assertEqual(finish.status_code, 200)
        app_media = Media.objects.get(pk=uid)
        self.assertEqual(app_media.kind, 'app')
        self.assertEqual(app_media.status, 'ready')
        self.assertTrue(app_media.public)

        txt_bytes = b'Hello xyz notes and instructions'
        r2 = self.post_json('/api/uploads/start/', {'name': 'xyz_notes.txt', 'size': len(txt_bytes), 'kind': 'file'})
        self.assertEqual(r2.status_code, 200)
        uid2 = r2.json()['id']
        self.assertEqual(self.client.post(f'/api/uploads/{uid2}/chunk/?offset=0', txt_bytes, content_type='application/octet-stream').status_code, 200)
        self.assertEqual(self.post_json(f'/api/uploads/{uid2}/finish/', {'public': True}).status_code, 200)
        txt_media = Media.objects.get(pk=uid2)
        self.assertEqual(txt_media.kind, 'file')
        self.assertEqual(txt_media.status, 'ready')
        self.assertTrue(txt_media.public)

        guest = Client()
        dl_app = guest.get(f'/media/{app_media.pk}/file/?download=1')
        self.assertEqual(dl_app.status_code, 200)
        self.assertIn('attachment;', dl_app['Content-Disposition'])
        self.assertEqual(b''.join(dl_app.streaming_content), apk_bytes)

        detail_txt = guest.get(f'/media/{txt_media.pk}/')
        self.assertEqual(detail_txt.status_code, 200)
        self.assertContains(detail_txt, 'Hello xyz notes and instructions')

    def test_chrome_style_home_search_and_category_tabs(self):
        vid = self.media(public=True, kind='video')
        vid.title = 'xyz movie clip'; vid.filename = 'xyz_video.mp4'; vid.save()
        sh = self.media(public=True, kind='short')
        sh.title = 'xyz short reel'; sh.filename = 'xyz_short.mp4'; sh.save()
        mp3 = self.media(public=True, kind='music')
        mp3.title = 'xyz audio song'; mp3.filename = 'xyz_song.mp3'; mp3.save()
        img = self.media(public=True, kind='photo')
        img.title = 'xyz wallpaper image'; img.filename = 'xyz_pic.jpg'; img.save()
        app_item = self.media(public=True, kind='app')
        app_item.title = 'xyz utility app'; app_item.filename = 'xyz_tool.apk'; app_item.save()
        txt_item = self.media(public=True, kind='file')
        txt_item.title = 'xyz readme text'; txt_item.filename = 'xyz_doc.txt'; txt_item.save()

        guest = Client()
        all_res = guest.get('/', {'q': 'xyz', 'tab': 'all'})
        self.assertEqual(all_res.status_code, 200)
        self.assertEqual({m.pk for m in all_res.context['page']}, {vid.pk, sh.pk, mp3.pk, img.pk, app_item.pk, txt_item.pk})

        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'images'}).context['page']}, {img.pk})
        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'short'}).context['page']}, {sh.pk})
        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'video'}).context['page']}, {vid.pk})
        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'app'}).context['page']}, {app_item.pk})
        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'mp3'}).context['page']}, {mp3.pk})
        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'txt'}).context['page']}, {txt_item.pk})
        self.assertEqual({m.pk for m in guest.get('/', {'q': 'xyz', 'tab': 'files'}).context['page']}, {vid.pk, sh.pk, mp3.pk, img.pk, app_item.pk, txt_item.pk})

    def test_apps_page_renders_store_and_server_apps_json(self):
        app_item = self.media(public=True, kind='app')
        app_item.title = 'Pocket Sync APK'; app_item.filename = 'pocket_sync.apk'; app_item.save()
        guest = Client()
        res = guest.get('/apps/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Pocket Sync APK')


class AdminTelemetryPermissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='regularuser', password='StrongPassword123!')
        self.admin = User.objects.create_user(username='staffadmin', password='StrongPassword123!', is_staff=True)

    def test_system_stats_admin_only(self):
        # Anonymous redirected to login
        r = self.client.get('/api/system/stats/')
        self.assertEqual(r.status_code, 302)

        # Ordinary user blocked with 403
        self.client.force_login(self.user)
        r = self.client.get('/api/system/stats/')
        self.assertEqual(r.status_code, 403)
        r2 = self.client.get('/server-status/')
        self.assertEqual(r2.status_code, 403)

        # Staff user allowed with 200 and JSON payload
        self.client.force_login(self.admin)
        r = self.client.get('/api/system/stats/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn('cpu_pct', data)
        self.assertIn('mem_pct', data)
        self.assertIn('services', data)
        r2 = self.client.get('/server-status/')
        self.assertEqual(r2.status_code, 200)
