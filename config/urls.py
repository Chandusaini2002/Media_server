from django.contrib import admin
from django.urls import path
from core import views as v
from core import api as a

urlpatterns=[
 path('library/shared/',v.private_shared,name='private_shared'),
 path('media/<uuid:pk>/share/',v.share_action,name='share_action'),
 path('api/search/',v.search_suggestions),
 path('api/system/stats/',v.system_stats,name='system_stats'),
 path('api/server/hardware/',v.server_hardware,name='server_hardware'),
 path('settings/avatar/',v.avatar_upload),path('avatar/<str:username>/',v.avatar_file),path('api/media/<uuid:pk>/status/',v.media_status),path('api/media/<uuid:pk>/view/',v.media_view_hit,name='media_view_hit'),path('api/media/<uuid:pk>/like/',v.media_like_toggle,name='media_like_toggle'),path('api/media/<uuid:pk>/comment/',v.media_comment_create,name='media_comment_create'),
 path('admin/',admin.site.urls),path('',v.browse,name='home'),
 path('login/',v.auth_page,name='login'),path('signup/',v.auth_page,{'signup':True},name='signup'),path('logout/',v.signout,name='logout'),
 path('videos/',v.browse,{'section':'video'}),path('shorts/',v.browse,{'section':'short'}),path('music/',v.browse,{'section':'music'}),path('photos/',v.browse,{'section':'photo'}),
 path('images/',v.browse,{'section':'images'},name='images'),path('apps/',v.browse,{'section':'app'},name='apps'),path('files/',v.browse,{'section':'file'},name='files'),
 path('library/',v.browse,{'section':'library'},name='library'),path('trash/',v.browse,{'section':'trash'}),path('favorites/',v.browse,{'section':'favorites'}),path('history/',v.browse,{'section':'history'}),path('playlists/',v.browse,{'section':'playlists'}),
 path('creator/<str:username>/',v.browse,name='creator'),path('creator/<str:username>/follow/',v.toggle_follow,name='toggle_follow'),path('settings/',v.profile),path('server-status/',v.server_status_page,name='server_status'),path('messages/',v.messages_page,name='messages'),
 path('media/<uuid:pk>/',v.detail,name='detail'),path('media/<uuid:pk>/file/',v.stream,name='stream'),path('media/<uuid:pk>/thumbnail/',v.stream,{'asset':'thumb'},name='thumb'),path('media/<uuid:pk>/thumbnail/upload/',v.media_thumbnail_upload,name='media_thumbnail_upload'),path('media/<uuid:pk>/action/',v.media_action,name='media_action'),
 path('media/<uuid:pk>/favorite/',v.favorite),path('media/<uuid:pk>/progress/',v.progress),
 path('folders/action/',v.folder_action),path('playlists/action/',v.playlist_action),
 path('upload/',v.upload_page),path('api/uploads/start/',v.upload_start),path('api/uploads/<uuid:pk>/chunk/',v.upload_chunk),path('api/uploads/<uuid:pk>/finish/',v.upload_finish),path('api/uploads/<uuid:pk>/cancel/',v.upload_cancel),

 # Android & Mobile REST API v1
 path('api/v1/ping/',a.ping),
 path('api/v1/auth/login/',a.api_login),
 path('api/v1/auth/signup/',a.api_signup),
 path('api/v1/auth/logout/',a.api_logout),
 path('api/v1/auth/web-session/',a.api_web_session),
 path('api/v1/feed/',a.api_feed),
 path('api/v1/search/',v.search_suggestions),
 path('api/v1/media/<uuid:pk>/',a.api_media_detail),
 path('api/v1/media/<uuid:pk>/action/',a.api_media_action),
 path('api/v1/media/<uuid:pk>/favorite/',a.api_favorite),
 path('api/v1/media/<uuid:pk>/progress/',a.api_progress),
 path('api/v1/media/<uuid:pk>/share/',a.api_share_action),
 path('api/v1/media/<uuid:pk>/status/',a.api_media_status),
 path('api/v1/shared/',a.api_shared),
 path('api/v1/folders/',a.api_folders),
 path('api/v1/folders/action/',a.api_folder_action),
 path('api/v1/playlists/',a.api_playlists),
 path('api/v1/playlists/action/',a.api_playlist_action),
 path('api/v1/profile/',a.api_profile),
 path('api/v1/profile/avatar/',a.api_avatar_upload),
 path('api/v1/uploads/start/',a.api_upload_start),
 path('api/v1/uploads/<uuid:pk>/chunk/',a.api_upload_chunk),
 path('api/v1/uploads/<uuid:pk>/finish/',a.api_upload_finish),
 path('api/v1/uploads/<uuid:pk>/cancel/',a.api_upload_cancel),
]
