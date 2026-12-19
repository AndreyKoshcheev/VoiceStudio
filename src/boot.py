"""Thin entry point: workers start without loading the desktop UI."""
import multiprocessing as mp
import os
import sys
import traceback


def _show_fatal_error(message):
    """Show a native dialog even when Qt or the console is unavailable."""
    try:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, 'Voice Studio — ошибка запуска', 0x10)
        else:
            print(message, file=sys.stderr)
    except Exception:
        pass


if __name__ == '__main__':
    mp.freeze_support()
    log_dir = None
    try:
        from app_paths import app_root, resolve_root
        work_root = resolve_root()
        log_dir = work_root / 'data/logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        if sys.stderr is None:
            sys.stderr = (log_dir / 'runtime.log').open('a', encoding='utf-8', buffering=1)
        if sys.stdout is None:
            sys.stdout = sys.stderr
        if '--verify-installation' in sys.argv:
            from verify import run
            raise SystemExit(run(app_root(), packaged=True))
        from main import main
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        log_path = (log_dir / 'startup-error.log') if log_dir else None
        if log_path is not None:
            try:
                log_path.write_text(details, encoding='utf-8')
            except OSError:
                pass
        last_line = details.strip().splitlines()[-1] if details.strip() else 'Неизвестная ошибка'
        message = 'Не удалось запустить Voice Studio.\n\n' + last_line
        if log_path is not None:
            message += f'\n\nПодробности: {log_path}'
        _show_fatal_error(message)
        raise SystemExit(1)
