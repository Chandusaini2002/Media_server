 # =========================================================
# MEDIA SERVER — CLEAN VERSION
# =========================================================
import shutil
import os
import sqlite3
from datetime import datetime

from flask import (
    Flask,
    request,
    render_template,
    jsonify,
    send_from_directory,
    Response
)

from werkzeug.utils import secure_filename


# =========================================================
# CREATE FLASK APP
# =========================================================
app = Flask(
    __name__,
    template_folder="templates",
    static_folder="static"
)


# =========================================================
# PROJECT PATHS
# =========================================================
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

VIDEO_FOLDER = os.path.join(UPLOAD_FOLDER, "videos")
MUSIC_FOLDER = os.path.join(UPLOAD_FOLDER, "music")
IMAGE_FOLDER = os.path.join(UPLOAD_FOLDER, "images")
THUMBNAIL_FOLDER = os.path.join(UPLOAD_FOLDER, "music_thumbnails")
DELETED_VIDEO_FOLDER = os.path.join(UPLOAD_FOLDER, "videos_deleted")



DATABASE = os.path.join(BASE_DIR, "media.db")


# =========================================================
# CREATE DATABASE
# =========================================================
def init_database():

    conn = sqlite3.connect(DATABASE)

    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS videos(

        id INTEGER PRIMARY KEY AUTOINCREMENT,

        title TEXT,

        filename TEXT UNIQUE,

        upload_date TEXT,

        views INTEGER DEFAULT 0



)
""")

    conn.commit()
    conn.close()


# =========================================================
# GET VIDEOS FROM DATABASE
# =========================================================
def get_videos():

    conn = sqlite3.connect(DATABASE)

    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    cursor.execute(
        "SELECT * FROM videos ORDER BY id DESC"
    )

    videos = cursor.fetchall()

    conn.close()

    return videos


# =========================================================
# HOME PAGE
# =========================================================
@app.route("/")
def home():

    videos = get_videos()

    return render_template(
        "home.html",
        videos=videos
    )


# =========================================================
# MUSIC PAGE
# =========================================================
@app.route("/music")
def music():

    songs = []

    if os.path.exists(MUSIC_FOLDER):

        files = os.listdir(MUSIC_FOLDER)

        for file in files:

            if file.endswith(".mp3"):

                base_name = file.rsplit(".", 1)[0]

                thumbnail = "default.jpg"

                # CHECK THUMBNAIL
                for ext in ["jpg", "jpeg", "png"]:

                    thumb_file = (
                        f"{base_name}.{ext}"
                    )

                    thumb_path = os.path.join(
                        THUMBNAIL_FOLDER,
                        thumb_file
                    )

                    if os.path.exists(thumb_path):

                        thumbnail = thumb_file
                        break

                songs.append({
                    "name": file,
                    "thumbnail": thumbnail
                })

    return render_template(
        "music.html",
        songs=songs
    )


# =========================================================
# IMAGES PAGE
# =========================================================
@app.route("/images")
def images_page():

    images = []

    if os.path.exists(IMAGE_FOLDER):

        for filename in os.listdir(IMAGE_FOLDER):

            file_path = os.path.join(
                IMAGE_FOLDER,
                filename
            )

            if os.path.isfile(file_path):

                timestamp = os.path.getmtime(
                    file_path
                )

                images.append({

                    "name": filename,

                    "date": datetime.fromtimestamp(
                        timestamp
                    ).strftime(
                        "%d %b %Y %I:%M %p"
                    ),

                    "timestamp": timestamp
                })

        # NEWEST FIRST
        images.sort(
            key=lambda x: x["timestamp"],
            reverse=True
        )

    return render_template(
        "images.html",
        images=images
    )


# =========================================================
# UPLOAD VIDEO
# =========================================================
@app.route("/upload-video", methods=["POST"])
def upload_video():

    file = request.files.get("video_file")

    if not file:
        return jsonify({
            "status": "fail"
        })

    title = request.form.get(
        "video_title",
        ""
    ).strip()

    title = title[:30]

    ext = os.path.splitext(file.filename)[1]

    filename = secure_filename(title) + ext
        
    
    file.save(
        os.path.join(VIDEO_FOLDER, filename)
    )

    # SAVE DATABASE
    conn = sqlite3.connect(DATABASE)

    cursor = conn.cursor()

    cursor.execute(
        """
        INSERT INTO videos
        (title, filename, upload_date)
        VALUES (?,?,?)
        """,
        (
            title,
            filename,
            datetime.now().strftime("%Y-%m-%d")
        )
)

    conn.commit()
    conn.close()

    return jsonify({
        "status": "success"
    })


# =========================================================
# UPLOAD IMAGE
# =========================================================
@app.route("/upload-image", methods=["POST"])
def upload_image():

    file = request.files.get("image_file")

    if not file:
        return jsonify({
            "status": "fail"
        })

    filename = secure_filename(file.filename)

    file.save(
        os.path.join(IMAGE_FOLDER, filename)
    )

    return jsonify({
        "status": "success"
    })


# =========================================================
# UPLOAD MUSIC + THUMBNAIL
# =========================================================
@app.route("/upload-music", methods=["POST"])
def upload_music():

    music = request.files.get("music_file")

    image = request.files.get("image_file")

    if not music:
        return jsonify({
            "status": "fail"
        })

    # SAVE MUSIC
    music_filename = secure_filename(
        music.filename
    )

    music.save(
        os.path.join(
            MUSIC_FOLDER,
            music_filename
        )
    )

    # SAVE THUMBNAIL
    if image:

        ext = image.filename.rsplit(".",1)[1]

        image_filename = (
            music_filename.rsplit(".",1)[0]
            + "."
            + ext
        )

        image.save(
            os.path.join(
                THUMBNAIL_FOLDER,
                image_filename
            )
        )

    return jsonify({
        "status": "success"
    })


# =========================================================
# ACCESS MEDIA FILES
# =========================================================
@app.route("/uploads/<media_type>/<path:filename>")
def serve_media(media_type, filename):

    folder_map = {

        "videos": VIDEO_FOLDER,

        "music": MUSIC_FOLDER,

        "images": IMAGE_FOLDER,

        "music_thumbnails":
            THUMBNAIL_FOLDER
    }

    return send_from_directory(
        folder_map[media_type],
        filename
    )


# =========================================================
# VIDEO STREAMING
# =========================================================
@app.route("/stream/videos/<path:filename>")
def stream_video(filename):

    video_path = os.path.join(
        VIDEO_FOLDER,
        filename
    )

    if not os.path.exists(video_path):
        return "Video not found", 404

    file_size = os.path.getsize(video_path)

    range_header = request.headers.get(
        "Range",
        None
    )

    # SEND FULL FILE
    if not range_header:

        return send_from_directory(
            VIDEO_FOLDER,
            filename
        )

    # RANGE REQUEST
    byte1, byte2 = 0, None

    match = (
        range_header
        .replace("bytes=", "")
        .split("-")
    )

    if match[0]:
        byte1 = int(match[0])

    if len(match) > 1 and match[1]:
        byte2 = int(match[1])

    length = (
        file_size - byte1
        if byte2 is None
        else byte2 - byte1 + 1
    )

    with open(video_path, "rb") as f:

        f.seek(byte1)

        data = f.read(length)

    response = Response(
        data,
        206,
        mimetype="video/mp4",
        direct_passthrough=True
    )

    response.headers.add(
        "Content-Range",
        f"bytes {byte1}-{byte1+length-1}/{file_size}"
    )

    response.headers.add(
        "Accept-Ranges",
        "bytes"
    )

    response.headers.add(
        "Content-Length",
        str(length)
    )

    return response



@app.route("/view/<path:filename>", methods=["POST"])
def add_view(filename):

    conn = sqlite3.connect(DATABASE)

    cursor = conn.cursor()

    cursor.execute(
        """
        UPDATE videos
        SET views = views + 1
        WHERE filename = ?
        """,
        (filename,)
    )

    conn.commit()
    conn.close()

    return jsonify({
        "status": "success"
    })
 
# =========================================================
# DELETE FILE
# =========================================================
@app.route("/delete", methods=["POST"])
def delete_file():

    data = request.get_json()

    filename = data.get("filename")

    media_type = data.get("media_type")

    password = data.get("password")

    # CHECK PASSWORD
    if password != "admin123":

        return jsonify({
            "status": "fail",
            "message": "Wrong password"
        }), 403

    folder_map = {

        "videos": VIDEO_FOLDER,

        "music": MUSIC_FOLDER,

        "images": IMAGE_FOLDER,

        "music_thumbnails": THUMBNAIL_FOLDER

    }

    if media_type not in folder_map:

        return jsonify({
            "status": "fail",
            "message": "Invalid media type"
        }), 400

    file_path = os.path.join(
        folder_map[media_type],
        filename
    )

    # DELETE FILE
    if os.path.exists(file_path):

        deleted_path = os.path.join(
            DELETED_VIDEO_FOLDER,
            filename
        )

        shutil.move(
            file_path,
            deleted_path
        )

    # DELETE VIDEO FROM DATABASE
    if media_type == "videos":

        conn = sqlite3.connect(DATABASE)

        cursor = conn.cursor()

        cursor.execute(
            """
            DELETE FROM videos
            WHERE filename = ?
            """,
            (filename,)
        )

        conn.commit()

        conn.close()

    # DELETE MUSIC THUMBNAIL
    elif media_type == "music":

        base_name = os.path.splitext(filename)[0]

        for ext in ["jpg", "jpeg", "png"]:

            thumb = os.path.join(
                THUMBNAIL_FOLDER,
                base_name + "." + ext
            )

            if os.path.exists(thumb):

                os.remove(thumb)

                break

    return jsonify({
        "status": "success"
    })

@app.route("/search-suggestions")
def search_suggestions():

    query = request.args.get(
        "q",
        ""
    ).strip().lower()

    if not query:

        return jsonify([])

    results = []

    # ------------------------
    # Videos
    # ------------------------

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT id,title
        FROM videos
        WHERE title LIKE ?
        ORDER BY views DESC
        LIMIT 5
        """,
        (f"%{query}%",)
    )

    for row in cursor.fetchall():

        results.append({

            "type":"video",

            "title":row["title"],

            "url":f"/watch/{row['id']}"

        })

    conn.close()

    # ------------------------
    # Music
    # ------------------------

    if os.path.exists(MUSIC_FOLDER):

        for file in os.listdir(MUSIC_FOLDER):

            if query in file.lower():

                results.append({

                    "type":"music",

                    "title":file,

                    "url":"/music"

                })

    # ------------------------
    # Images
    # ------------------------

    if os.path.exists(IMAGE_FOLDER):

        for file in os.listdir(IMAGE_FOLDER):

            if query in file.lower():

                results.append({

                    "type":"image",

                    "title":file,

                    "url":"/images"

                })

    return jsonify(results[:10])

# =========================================================
# START SERVER
# =========================================================
if __name__ == "__main__":

    os.makedirs(
        VIDEO_FOLDER,
        exist_ok=True
    )

    os.makedirs(
        MUSIC_FOLDER,
        exist_ok=True
    )

    os.makedirs(
        IMAGE_FOLDER,
        exist_ok=True
    )

    os.makedirs(
        THUMBNAIL_FOLDER,
        exist_ok=True
    )

    os.makedirs(
        DELETED_VIDEO_FOLDER,
        exist_ok=True
    )

    init_database()

    app.run(
        host="0.0.0.0",
        port=8000,
        debug=True
    )