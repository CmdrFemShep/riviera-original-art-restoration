"""Install or restore a verified Riviera artwork package with original backups."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ALLOWED = {'data.bin', 'data_en.bin'}
BACKUP_NAME = '.riviera-original-art-backup'


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def game_running():
    if os.name != 'nt':
        return False
    result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq Riviera.exe', '/NH'],
                            capture_output=True, text=True, check=True,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return 'riviera.exe' in result.stdout.lower()


def atomic_copy(source, target):
    target = Path(target)
    descriptor, tmp = tempfile.mkstemp(prefix='.riviera-art-', suffix='.tmp', dir=target.parent)
    os.close(descriptor)
    tmp = Path(tmp)
    try:
        shutil.copyfile(source, tmp)
        if digest(tmp) != digest(source):
            raise RuntimeError(f'Copy verification failed: {target.name}')
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()


def check_manifest(manifest):
    if not isinstance(manifest, dict):
        raise ValueError('Package manifest must be an object')
    files = manifest.get('files')
    if not isinstance(files, dict) or not files or not set(files) <= ALLOWED:
        raise ValueError('Package contains unsupported file paths')
    for record in files.values():
        if not isinstance(record, dict):
            raise ValueError('Invalid file record')
        for key in ('original_sha256', 'modded_sha256'):
            value = record.get(key)
            if not valid_hash(value):
                raise ValueError(f'Invalid {key}')
        previous = record.get('previous_modded_sha256', [])
        if not isinstance(previous, list) or not all(valid_hash(value) for value in previous):
            raise ValueError('Invalid previous_modded_sha256')


def valid_hash(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in '0123456789abcdef' for c in value))


def supported_hashes(record):
    return {record['original_sha256'], record['modded_sha256'],
            *record.get('previous_modded_sha256', [])}


def require_hash(path, expected, message):
    if digest(path) != expected:
        raise RuntimeError(message)


def atomic_write(path, data):
    path = Path(path)
    descriptor, tmp = tempfile.mkstemp(prefix='.riviera-art-', suffix='.tmp', dir=path.parent)
    tmp = Path(tmp)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def apply_transaction(assets, sources, expected, current):
    """Stage both outputs and preserve their exact prestates for rollback."""
    with tempfile.TemporaryDirectory(prefix='.riviera-art-transaction-', dir=assets) as temp:
        temp = Path(temp)
        staged, snapshots = {}, {}
        for name, source in sources.items():
            snapshots[name] = temp / ('before-' + name)
            staged[name] = temp / ('after-' + name)
            shutil.copyfile(assets / name, snapshots[name])
            require_hash(snapshots[name], current[name], f'{name} changed during preparation')
            shutil.copyfile(source, staged[name])
            require_hash(staged[name], expected[name], f'Staged file integrity check failed: {name}')
        attempted = []
        try:
            for name in sources:
                if current[name] == expected[name]:
                    continue
                # Record before copying so even a failure following replacement
                # restores this file's exact pre-install state.
                attempted.append(name)
                atomic_copy(staged[name], assets / name)
                require_hash(assets / name, expected[name], f'Installed file integrity check failed: {name}')
        except BaseException as error:
            failures = []
            for name in reversed(attempted):
                try:
                    atomic_copy(snapshots[name], assets / name)
                    require_hash(assets / name, current[name], f'Rollback integrity check failed: {name}')
                except BaseException as rollback_error:
                    failures.append(f'{name}: {rollback_error}')
            if failures:
                raise RuntimeError('Operation failed; rollback also failed: ' + '; '.join(failures)) from error
            raise


def install(game, package, running_check=game_running):
    if running_check():
        raise RuntimeError('Close Riviera before installing or restoring the artwork mod')
    game, package = Path(game).resolve(), Path(package).resolve()
    assets = game / 'assets'
    if not (game / 'Riviera.exe').is_file() or not assets.is_dir():
        raise ValueError('This is not the Riviera game folder')
    manifest = json.loads((package / 'package.json').read_text(encoding='utf-8'))
    check_manifest(manifest)
    backup = assets / BACKUP_NAME
    if backup.is_symlink():
        raise ValueError('Backup folder must not be a symbolic link')
    metadata = backup / 'package.json'
    old_metadata = metadata.read_bytes() if metadata.exists() else None
    existing = json.loads(old_metadata) if old_metadata is not None else {'files': {}}
    if old_metadata is not None:
        check_manifest(existing)
        for name, record in existing['files'].items():
            require_hash(backup / name, record['original_sha256'],
                         f'Original backup integrity check failed: {name}')
            if digest(assets / name) not in supported_hashes(record):
                raise RuntimeError(f'{name} was changed after installation; refusing to overwrite it')
    merged = dict(existing)
    merged.update(manifest)
    merged['files'] = dict(existing['files'])
    current_hashes = {}
    for name, record in manifest['files'].items():
        if digest(package / name) != record['modded_sha256']:
            raise RuntimeError(f'Package integrity check failed: {name}')
        current = digest(assets / name)
        current_hashes[name] = current
        prior = existing['files'].get(name)
        if prior and prior['original_sha256'] != record['original_sha256']:
            raise RuntimeError(f'Existing backup belongs to another version: {name}')
        supported = supported_hashes(record)
        if prior:
            supported.update(supported_hashes(prior))
        if current not in supported:
            raise RuntimeError(f'{name} differs from this package\'s supported game build')
        if current != record['original_sha256']:
            if not (backup / name).is_file() or digest(backup / name) != record['original_sha256']:
                raise RuntimeError(f'Installed mod has no verified original backup: {name}')
        if (backup / name).exists() and digest(backup / name) != record['original_sha256']:
            raise RuntimeError(f'Existing backup belongs to another version: {name}')
        saved_record = dict(record)
        previous = set(record.get('previous_modded_sha256', []))
        if prior:
            previous.update(prior.get('previous_modded_sha256', []))
            previous.add(prior['modded_sha256'])
        previous.discard(record['modded_sha256'])
        previous.discard(record['original_sha256'])
        if previous:
            saved_record['previous_modded_sha256'] = sorted(previous)
        merged['files'][name] = saved_record
    backup.mkdir(exist_ok=True)
    for name, record in manifest['files'].items():
        if not (backup / name).exists():
            atomic_copy(assets / name, backup / name)
        require_hash(backup / name, record['original_sha256'],
                     f'Original backup integrity check failed: {name}')
    atomic_write(metadata, json.dumps(merged, indent=2).encode('utf-8'))
    try:
        apply_transaction(assets, {name: package / name for name in manifest['files']},
                          {name: record['modded_sha256'] for name, record in manifest['files'].items()},
                          current_hashes)
    except BaseException:
        if old_metadata is None:
            metadata.unlink(missing_ok=True)
        else:
            atomic_write(metadata, old_metadata)
        raise
    return {'installed': True, 'files': list(manifest['files']), 'backup': str(backup)}


def restore(game, running_check=game_running):
    if running_check():
        raise RuntimeError('Close Riviera before installing or restoring the artwork mod')
    game = Path(game).resolve()
    assets = game / 'assets'
    if not (game / 'Riviera.exe').is_file() or not assets.is_dir():
        raise ValueError('This is not the Riviera game folder')
    backup = assets / BACKUP_NAME
    if backup.is_symlink():
        raise ValueError('Backup folder must not be a symbolic link')
    manifest = json.loads((backup / 'package.json').read_text(encoding='utf-8'))
    check_manifest(manifest)
    current_hashes = {}
    for name, record in manifest['files'].items():
        if digest(backup / name) != record['original_sha256']:
            raise RuntimeError(f'Original backup integrity check failed: {name}')
        current_hashes[name] = digest(assets / name)
        if current_hashes[name] not in supported_hashes(record):
            raise RuntimeError(f'{name} was changed after installation; refusing to overwrite it')
    apply_transaction(assets, {name: backup / name for name in manifest['files']},
                      {name: record['original_sha256'] for name, record in manifest['files'].items()},
                      current_hashes)
    return {'restored': True, 'files': list(manifest['files']), 'backup_retained': str(backup)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'restore'))
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--package', type=Path)
    args = parser.parse_args()
    if args.action == 'install':
        if not args.package:
            parser.error('--package is required for install')
        result = install(args.game, args.package)
    else:
        result = restore(args.game)
    print(json.dumps(result, indent=2))
