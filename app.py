import sqlite3
from datetime import datetime
import os
import mimetypes
from flask import send_from_directory
from flask import Flask, request, render_template, jsonify, Response
from werkzeug.utils import secure_filename

app = Flask(__name__)

UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'mp4', 'mkv', 'jpg', 'jpeg', 'png', 'gif', 'mp3'}
DATABASE = "media.db"

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER


# ================= DATABASE SETUP =================

def init_db():
    conn = sqlite3.connect(DATABASE)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT UNIQUE,
            views INTEGER DEFAULT 0,
            upload_date TEXT
        )
    """)

    conn.commit()
    conn.close()


# ================= HELPER =================

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


# ================= HOME =================

@app.route('/')
def index():

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    c.execute("SELECT * FROM videos ORDER BY id DESC")
    videos = c.fetchall()
    conn.close()

    media = {
        'videos': videos,
        'images': os.listdir('uploads/images') if os.path.exists('uploads/images') else [],
        'music': os.listdir('uploads/music') if os.path.exists('uploads/music') else []
    }

    return render_template('index.html', media=media)

# ================= UPLOAD =================

@app.route('/upload', methods=['POST'])
def upload():
    file = request.files.get('file')
    new_name = request.form.get('new_name')

    if not file or not allowed_file(file.filename):
        return jsonify({'status': 'fail'})

    ext = file.filename.rsplit('.', 1)[1].lower()

    if new_name:
        filename = secure_filename(new_name) + '.' + ext
    else:
        filename = secure_filename(file.filename)

    if ext in ['mp4', 'mkv']:
        folder = 'videos'
    elif ext in ['jpg', 'jpeg', 'png', 'gif']:
        folder = 'images'
    elif ext in ['mp3']:
        folder = 'music'
    else:
        return jsonify({'status': 'fail'})

    save_path = os.path.join(UPLOAD_FOLDER, folder)
    os.makedirs(save_path, exist_ok=True)

    file.save(os.path.join(save_path, filename))

    # 🔥 Insert into database if video
    if folder == "videos":
        conn = sqlite3.connect(DATABASE)
        c = conn.cursor()

        upload_time = datetime.now().strftime("%Y-%m-%d")

        try:
            c.execute(
                "INSERT INTO videos (filename, upload_date) VALUES (?, ?)",
                (filename, upload_time)
            )
        except sqlite3.IntegrityError:
            pass  # already exists

        conn.commit()
        conn.close()

    return jsonify({'status': 'success'})


# ================= VIDEO STREAM =================

@app.route('/stream/<media_type>/<filename>')
def stream_video(media_type, filename):
    path = os.path.join(UPLOAD_FOLDER, media_type, filename)
    file_size = os.path.getsize(path)
    range_header = request.headers.get('Range', None)

    if not range_header:
        with open(path, 'rb') as f:
            data = f.read()
        return Response(data, mimetype="video/mp4")

    byte1, byte2 = 0, None
    m = range_header.replace('bytes=', '').split('-')
    byte1 = int(m[0])
    if len(m) > 1 and m[1]:
        byte2 = int(m[1])

    length = (byte2 - byte1 + 1) if byte2 else (file_size - byte1)

    with open(path, 'rb') as f:
        f.seek(byte1)
        data = f.read(length)

    resp = Response(data, 206, mimetype="video/mp4", direct_passthrough=True)
    resp.headers.add('Content-Range',
                     f'bytes {byte1}-{byte1 + length - 1}/{file_size}')
    resp.headers.add('Accept-Ranges', 'bytes')
    return resp


# ================= GET VIDEO DATA + INCREASE VIEWS =================

@app.route('/video_data/<filename>')
def video_data(filename):
    conn = sqlite3.connect(DATABASE)
    c = conn.cursor()

    # Increase view count
    c.execute("UPDATE videos SET views = views + 1 WHERE filename=?", (filename,))
    conn.commit()

    # Fetch updated data
    c.execute("SELECT views, upload_date FROM videos WHERE filename=?", (filename,))
    data = c.fetchone()

    conn.close()

    if data:
        return jsonify({
            "views": data[0],
            "upload_date": data[1]
        })

    return jsonify({
        "views": 0,
        "upload_date": "Unknown"
    })


# ================= STATIC FILE ACCESS =================

@app.route('/uploads/<media_type>/<filename>')
def uploaded_file(media_type, filename):
    return send_from_directory(
        os.path.join(app.config['UPLOAD_FOLDER'], media_type),
        filename
    )


# ================= DELETE FILE =================

@app.route('/delete', methods=['POST'])
def delete_file():
    data = request.json
    filename = data.get('filename')
    media_type = data.get('media_type')
    password = data.get('password')

    if password != "admin123":
        return jsonify({'status': 'fail', 'reason': 'Wrong password'}), 403

    file_path = os.path.join(app.config['UPLOAD_FOLDER'], media_type, filename)

    if not os.path.exists(file_path):
        return jsonify({'status': 'fail', 'reason': 'File not found'}), 404

    os.remove(file_path)

    # 🔥 Remove from database if video
    if media_type == "videos":
        conn = sqlite3.connect(DATABASE)
        c = conn.cursor()
        c.execute("DELETE FROM videos WHERE filename=?", (filename,))
        conn.commit()
        conn.close()

    return jsonify({'status': 'success'})


# ================= START SERVER =================

if __name__ == '__main__':
    os.makedirs('uploads/videos', exist_ok=True)
    os.makedirs('uploads/images', exist_ok=True)
    os.makedirs('uploads/music', exist_ok=True)

    init_db()

    app.run(host='0.0.0.0', port=8080, debug=True)
