"""Fast video preparation for Raspberry Pi: serve uploaded videos directly without slow CPU transcoding."""
import json
import subprocess


def inspect_video(source):
    result = subprocess.run(
        ['ffprobe', '-protocol_whitelist', 'file,pipe', '-v', 'error', '-show_streams', '-of', 'json', str(source)],
        capture_output=True, check=True, timeout=40
    )
    return next(
        s for s in json.loads(result.stdout)['streams']
        if s.get('codec_type') == 'video' and not s.get('disposition', {}).get('attached_pic')
    )


def prepare_video(media, source, video, audio):
    # Stream original video directly so uploads become ready in ~1-2s on Raspberry Pi
    return source
