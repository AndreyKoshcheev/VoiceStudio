"""Resolve writable application directories: portable folder or per-user fallback."""
from pathlib import Path
import os
import sys
import tempfile


def app_root():
    """Folder that contains the application (the project root or the folder with App/)."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent.parent
    return Path(__file__).resolve().parent.parent


def _is_writable_dir(path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, prefix='.write-test-', delete=True):
            pass
        return True
    except OSError:
        return False


def user_data_root():
    base = os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_DATA_HOME')
    if base:
        return Path(base) / 'VoiceStudio'
    return Path.home() / '.local' / 'share' / 'VoiceStudio'


def is_portable():
    return resolve_root() == app_root()


def resolve_root():
    """Return a writable root for presets, models, audio, cache and logs.

    Priority:
    1. VOICE_STUDIO_HOME environment variable (explicit override).
    2. The application folder itself when its data directory is writable
       (portable mode, the default for a ZIP distribution).
    3. %LOCALAPPDATA%\\VoiceStudio (or the platform equivalent), e.g. when the
       application is installed into a read-only folder.
    """
    override = os.environ.get('VOICE_STUDIO_HOME', '').strip()
    if override:
        path = Path(override).expanduser().resolve()
        if not _is_writable_dir(path):
            raise PermissionError(f'Папка из VOICE_STUDIO_HOME недоступна для записи: {path}')
        return path
    root = app_root()
    if _is_writable_dir(root / 'data'):
        return root
    fallback = user_data_root()
    if not _is_writable_dir(fallback):
        raise PermissionError(f'Нет доступной для записи папки для данных: {fallback}')
    return fallback
