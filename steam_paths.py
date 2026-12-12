"""Read-only Steam library discovery for Riviera, using only the standard library."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

APP_ID = '2891280'


def parse_vdf(text: str) -> dict:
    """Parse the string/object subset used by Steam's KeyValues VDF files."""
    tokens: list[tuple[str, str]] = []
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char.isspace() or char == '\ufeff':
            cursor += 1
            continue
        if text.startswith('//', cursor):
            end = text.find('\n', cursor)
            cursor = len(text) if end < 0 else end + 1
            continue
        if char in '{}':
            tokens.append((char, char))
            cursor += 1
            continue
        if char == '"':
            cursor += 1
            value = []
            while cursor < len(text) and text[cursor] != '"':
                char = text[cursor]
                if char == '\\' and cursor + 1 < len(text) and text[cursor + 1] in '\\"':
                    cursor += 1
                    char = text[cursor]
                value.append(char)
                cursor += 1
            if cursor == len(text):
                raise ValueError('Unterminated VDF string')
            cursor += 1
            tokens.append(('text', ''.join(value)))
            continue
        end = cursor
        while end < len(text) and not text[end].isspace() and text[end] not in '{}"':
            end += 1
        tokens.append(('text', text[cursor:end]))
        cursor = end

    position = 0

    def read_object(nested: bool, depth: int = 0) -> dict:
        nonlocal position
        if depth > 64:
            raise ValueError('VDF nesting is too deep')
        result = {}
        while position < len(tokens):
            kind, key = tokens[position]
            position += 1
            if kind == '}':
                if nested:
                    return result
                raise ValueError('Unexpected VDF closing brace')
            if kind != 'text' or position == len(tokens):
                raise ValueError('Expected a VDF key and value')
            kind, value = tokens[position]
            position += 1
            if kind == '{':
                result[key] = read_object(True, depth + 1)
            elif kind == 'text':
                result[key] = value
            else:
                raise ValueError('Expected a VDF value')
        if nested:
            raise ValueError('Unclosed VDF object')
        return result

    return read_object(False)


def _lookup(mapping: dict, key: str):
    return next((value for name, value in mapping.items() if name.casefold() == key.casefold()), None)


def _path(value) -> Path:
    return Path(os.path.expandvars(str(value))).expanduser().resolve()


def is_game_folder(path) -> bool:
    try:
        folder = _path(path)
        return ((folder / 'Riviera.exe').is_file()
                and (folder / 'assets' / 'data.bin').is_file()
                and (folder / 'assets' / 'data_en.bin').is_file())
    except (OSError, TypeError, ValueError):
        return False


def _registry_roots() -> Iterable[Path]:
    if os.name != 'nt':
        return
    try:
        import winreg
    except ImportError:
        return
    views = {winreg.KEY_READ,
             winreg.KEY_READ | getattr(winreg, 'KEY_WOW64_32KEY', 0),
             winreg.KEY_READ | getattr(winreg, 'KEY_WOW64_64KEY', 0)}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in (r'Software\Valve\Steam', r'Software\WOW6432Node\Valve\Steam'):
            for access in views:
                try:
                    with winreg.OpenKey(hive, subkey, 0, access) as key:
                        for name in ('SteamPath', 'InstallPath', 'SteamExe'):
                            try:
                                value, _ = winreg.QueryValueEx(key, name)
                                if isinstance(value, str) and value:
                                    path = _path(value)
                                    yield path.parent if name == 'SteamExe' else path
                            except (OSError, ValueError):
                                continue
                except OSError:
                    continue


def _default_roots() -> Iterable[Path]:
    yield from _registry_roots()
    for variable in ('ProgramFiles(x86)', 'ProgramFiles', 'PROGRAMFILES(X86)', 'PROGRAMFILES'):
        value = os.environ.get(variable)
        if value:
            yield Path(value) / 'Steam'
    if os.name == 'nt':
        drive = os.environ.get('SystemDrive', 'C:') + '\\'
        yield Path(drive) / 'Program Files (x86)' / 'Steam'
        yield Path(drive) / 'Program Files' / 'Steam'


def _read_vdf(path: Path) -> dict:
    try:
        return parse_vdf(path.read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeError, ValueError):
        return {}


def _library_paths(root: Path) -> Iterable[Path]:
    for source in (root / 'steamapps' / 'libraryfolders.vdf', root / 'config' / 'libraryfolders.vdf'):
        contents = _lookup(_read_vdf(source), 'libraryfolders')
        if not isinstance(contents, dict):
            continue
        for key, entry in contents.items():
            if not key.isdigit():
                continue
            value = _lookup(entry, 'path') if isinstance(entry, dict) else entry
            if isinstance(value, str) and value:
                try:
                    yield _path(value)
                except (OSError, ValueError):
                    continue


def _game_in_library(library: Path) -> Path | None:
    steamapps = library / 'steamapps'
    app = _lookup(_read_vdf(steamapps / f'appmanifest_{APP_ID}.acf'), 'AppState')
    install_dir = _lookup(app, 'installdir') if isinstance(app, dict) else None
    if (isinstance(install_dir, str) and install_dir
            and install_dir not in ('.', '..')
            and not any(char in install_dir for char in '/\\:')):
        game = steamapps / 'common' / install_dir
        if is_game_folder(game):
            return game.resolve()
    fallback = steamapps / 'common' / 'Riviera'
    return fallback.resolve() if is_game_folder(fallback) else None


def discover_games(extra_steam_roots=(), include_defaults: bool = True) -> list[Path]:
    """Return distinct valid installations; never select among multiple games."""
    pending = list(extra_steam_roots)
    if include_defaults:
        pending.extend(_default_roots())
    visited = set()
    games: dict[str, Path] = {}
    while pending:
        try:
            root = _path(pending.pop())
        except (OSError, TypeError, ValueError):
            continue
        identity = os.path.normcase(str(root))
        if identity in visited:
            continue
        visited.add(identity)
        if not root.is_dir():
            continue
        game = _game_in_library(root)
        if game is not None:
            games[os.path.normcase(str(game))] = game
        pending.extend(_library_paths(root))
    return sorted(games.values(), key=lambda path: os.path.normcase(str(path)))
