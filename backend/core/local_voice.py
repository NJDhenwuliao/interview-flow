"""Optional private local deployment file; environment variables take precedence."""
import json
from backend.core.paths import PROJECT_ROOT


def local_voice_settings():
    path=PROJECT_ROOT/'.local-backups'/'voice-runtime.json'
    if not path.is_file():return {}
    try:
        if path.stat().st_size>8192:raise ValueError()
        values=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(values,dict):raise ValueError()
        allowed={'LIVEKIT_URL','LIVEKIT_API_KEY','LIVEKIT_API_SECRET','VOICE_DB_PASSWORD','VOICE_DB_HOST','VOICE_DB_PORT','VOICE_DB_NAME'}
        return {key:value for key,value in values.items() if key in allowed and isinstance(value,str)}
    except (OSError,ValueError,TypeError):raise RuntimeError('Private local voice configuration is invalid') from None
