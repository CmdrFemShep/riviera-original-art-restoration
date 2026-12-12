"""Build, install, or restore Riviera's original-art restoration using Python 3.10+."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import mod_manager
from pc_tools import Archive, read_pck, write_pck
import steam_paths

HERE = Path(__file__).resolve().parent
ARCHIVES = {'data.bin', 'data_en.bin'}
MAX_ZIP_BYTES = 256 * 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_PORTRAIT_BYTES = 512 * 1024 * 1024
CG_PLAN = {
    'data/event/e_psp_13.pck': ('e_psp_13.webp', 'data/event/e_11.pck', 'e_11.webp'),
    'data/event/e_psp_14.pck': ('e_psp_14.webp', 'data/event/e_11.pck', 'e_11.webp'),
    'data/event/e_psp_15.pck': ('e_psp_15.webp', 'data/event/e_15.pck', 'e_15.webp'),
    'data/event/e_psp_16.pck': ('e_psp_16.webp', 'data/event/e_15.pck', 'e_15.webp'),
}
THUMB_PLAN = {
    'ext01/e_psp_13.webp': 'ext01/ext1_14.webp',
    'ext01/e_psp_14.webp': 'ext01/ext1_14.webp',
    'ext01/e_psp_15.webp': 'ext01/ext1_18.webp',
    'ext01/e_psp_16.webp': 'ext01/ext1_18.webp',
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def relative_member(value):
    if not isinstance(value, str) or not value or '\\' in value or ':' in value or '\0' in value:
        raise ValueError('Invalid relative asset path')
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ('', '.', '..') for part in value.split('/')):
        raise ValueError('Invalid relative asset path')
    return value


def validate_release(release):
    if not isinstance(release, dict) or release.get('format') != 1:
        raise ValueError('Unsupported release manifest format')
    archives = release.get('archives')
    if not isinstance(archives, dict) or set(archives) != ARCHIVES:
        raise ValueError('Release must describe exactly the two supported artwork archives')
    for record in archives.values():
        if not isinstance(record, dict) or not mod_manager.valid_hash(record.get('original_sha256')):
            raise ValueError('Invalid original archive hash')
        if not mod_manager.valid_hash(record.get('expected_modded_sha256')):
            raise ValueError('Invalid expected archive hash')
    repository = release.get('repository')
    if not isinstance(repository, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid GitHub repository')
    portraits = release.get('portraits')
    if not isinstance(portraits, dict) or not mod_manager.valid_hash(portraits.get('sha256')):
        raise ValueError('Invalid portrait asset hash')
    asset_name = relative_member(portraits.get('asset_name'))
    if '/' in asset_name or not asset_name.lower().endswith('.zip'):
        raise ValueError('Portrait asset must be a ZIP filename')
    url = urllib.parse.urlsplit(portraits.get('download_url', ''))
    prefix = '/' + repository + '/releases/download/'
    if url.scheme != 'https' or url.hostname != 'github.com' or not url.path.startswith(prefix):
        raise ValueError('Portrait download must be an HTTPS asset in this GitHub repository')
    files = portraits.get('files')
    if not isinstance(files, list) or len(files) != 62:
        raise ValueError('Release must describe exactly 62 portrait resources')
    paths, members = set(), set()
    for record in files:
        if not isinstance(record, dict):
            raise ValueError('Invalid portrait record')
        path = relative_member(record.get('path'))
        member = relative_member(record.get('zip_path'))
        if not re.fullmatch(r'data/(?:bustup|bustup_s)/[0-9]{4}(?:_2)?\.webp', path):
            raise ValueError('Portrait record targets an unsupported resource')
        if path in paths or member in members or not mod_manager.valid_hash(record.get('sha256')):
            raise ValueError('Duplicate portrait resource or invalid hash')
        paths.add(path)
        members.add(member)
    cgs = release.get('native_cgs')
    if not isinstance(cgs, list) or len(cgs) != 4:
        raise ValueError('Release must describe four original CG replacements')
    actual = {}
    for record in cgs:
        if not isinstance(record, dict):
            raise ValueError('Invalid native CG record')
        target = record.get('target_package')
        if target in actual:
            raise ValueError('Duplicate native CG target')
        actual[target] = (record.get('target_image'), record.get('source_package'), record.get('source_image'))
    if actual != CG_PLAN:
        raise ValueError('Unsupported native CG replacement plan')
    thumbs = release.get('native_thumbnails')
    if not isinstance(thumbs, dict) or thumbs.get('package') != 'data/event/extra.pck' or thumbs.get('replacements') != THUMB_PLAN:
        raise ValueError('Unsupported native thumbnail replacement plan')
    return release


def load_release(path):
    with Path(path).open('r', encoding='utf-8') as stream:
        return validate_release(json.load(stream))


class HTTPSGitHubRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        target = urllib.parse.urlsplit(new_url)
        host = (target.hostname or '').lower()
        if target.scheme != 'https' or not (host == 'github.com' or host.endswith('.githubusercontent.com')):
            raise RuntimeError('GitHub redirected the asset download to an unsupported address')
        return super().redirect_request(request, response, code, message, headers, new_url)


def download_portraits(release, destination, opener=None):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if opener is None:
        opener = urllib.request.build_opener(HTTPSGitHubRedirects())
    request = urllib.request.Request(release['portraits']['download_url'],
                                     headers={'User-Agent': 'Riviera-Original-Art-Restoration/' + str(release.get('version', '1'))})
    descriptor, temporary = tempfile.mkstemp(prefix='.portrait-download-', suffix='.zip', dir=destination.parent)
    import os
    os.close(descriptor)
    temporary = Path(temporary)
    try:
        total = 0
        checksum = hashlib.sha256()
        with opener.open(request, timeout=60) as response, temporary.open('wb') as output:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > MAX_ZIP_BYTES:
                    raise RuntimeError('Portrait download exceeds the supported asset size')
                checksum.update(block)
                output.write(block)
        if checksum.hexdigest() != release['portraits']['sha256']:
            raise RuntimeError('Portrait ZIP integrity check failed')
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def acquire_portraits(release, explicit, cache, adjacent=HERE, opener=None):
    if explicit is not None:
        source = Path(explicit).expanduser().resolve()
    else:
        source = Path(adjacent) / release['portraits']['asset_name']
        if not source.is_file():
            source = Path(cache) / release['portraits']['asset_name']
            if not source.is_file():
                print('Downloading the HD portrait asset pack...')
                return download_portraits(release, source, opener=opener)
    if not source.is_file() or source.stat().st_size > MAX_ZIP_BYTES:
        raise RuntimeError('Portrait ZIP is missing or exceeds the supported asset size')
    if mod_manager.digest(source) != release['portraits']['sha256']:
        raise RuntimeError('Portrait ZIP integrity check failed')
    return source


def read_portraits(release, source):
    if mod_manager.digest(source) != release['portraits']['sha256']:
        raise RuntimeError('Portrait ZIP integrity check failed')
    payloads = {}
    with zipfile.ZipFile(source) as archive:
        by_name = {}
        for info in archive.infolist():
            by_name.setdefault(info.filename, []).append(info)
        total = 0
        for record in release['portraits']['files']:
            member = relative_member(record['zip_path'])
            matches = by_name.get(member, [])
            if len(matches) != 1:
                raise RuntimeError('Portrait ZIP has a missing or duplicated member: ' + member)
            info = matches[0]
            total += info.file_size
            if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1:
                raise RuntimeError('Portrait ZIP member is not a regular unencrypted file: ' + member)
            if info.file_size > MAX_MEMBER_BYTES or total > MAX_PORTRAIT_BYTES:
                raise RuntimeError('Portrait ZIP members exceed supported sizes')
            # Read only the named member. No ZIP paths are ever extracted.
            payload = archive.read(info)
            if sha256(payload) != record['sha256']:
                raise RuntimeError('Portrait resource integrity check failed: ' + record['path'])
            payloads[record['path']] = payload
    return payloads


def webp_dimensions(payload):
    if len(payload) < 20 or payload[:4] != b'RIFF' or payload[8:12] != b'WEBP':
        raise ValueError('Portrait resource is not WebP')
    if struct.unpack_from('<I', payload, 4)[0] + 8 != len(payload):
        raise ValueError('WebP length is invalid')
    position = 12
    while position + 8 <= len(payload):
        kind = payload[position:position + 4]
        length = struct.unpack_from('<I', payload, position + 4)[0]
        body = payload[position + 8:position + 8 + length]
        if len(body) != length:
            raise ValueError('WebP chunk is truncated')
        if kind == b'VP8X' and length >= 10:
            return int.from_bytes(body[4:7], 'little') + 1, int.from_bytes(body[7:10], 'little') + 1
        if kind == b'VP8L' and length >= 5 and body[0] == 0x2f:
            bits = int.from_bytes(body[1:5], 'little')
            return (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
        if kind == b'VP8 ' and length >= 10 and body[3:6] == b'\x9d\x01\x2a':
            width, height = struct.unpack_from('<HH', body, 6)
            return width & 0x3fff, height & 0x3fff
        position += 8 + length + (length & 1)
    raise ValueError('WebP dimensions were not found')


def find_originals(game, release):
    assets = Path(game).resolve() / 'assets'
    sources = {}
    for name, record in release['archives'].items():
        expected = record['original_sha256']
        current = assets / name
        backup = assets / mod_manager.BACKUP_NAME / name
        if current.is_file() and mod_manager.digest(current) == expected:
            sources[name] = current
        elif backup.is_file() and mod_manager.digest(backup) == expected:
            sources[name] = backup
        else:
            raise RuntimeError(name + ' does not match the tested Steam build and has no verified original backup')
    return sources


def unique_pck(payload):
    entries = read_pck(payload)
    if len({name for name, _ in entries}) != len(entries):
        raise ValueError('An artwork package has duplicate entry names')
    return entries


def build_package(game, release, portraits_zip, output):
    validate_release(release)
    game, output = Path(game).expanduser().resolve(), Path(output).expanduser().resolve()
    if not steam_paths.is_game_folder(game):
        raise ValueError('Select the Riviera game folder containing Riviera.exe and assets')
    if output == game or output.is_relative_to(game):
        raise ValueError('The build folder must be outside the game folder')
    sources = find_originals(game, release)
    originals = {name: Archive(source) for name, source in sources.items()}
    portraits = read_portraits(release, portraits_zip)
    for path, payload in portraits.items():
        if path not in originals['data.bin'].files:
            raise ValueError('Portrait resource was not found in this game build: ' + path)
        if webp_dimensions(payload) != webp_dimensions(originals['data.bin'].read(path)):
            raise ValueError('Portrait canvas does not match the game resource: ' + path)
    replacements = {'data.bin': portraits, 'data_en.bin': {}}
    native = originals['data_en.bin']
    for row in release['native_cgs']:
        source_entries = dict(unique_pck(native.read(row['source_package'])))
        target_entries = unique_pck(native.read(row['target_package']))
        if row['source_image'] not in source_entries or row['target_image'] not in dict(target_entries):
            raise ValueError('A native CG image was not found')
        source_image = source_entries[row['source_image']]
        replacements['data_en.bin'][row['target_package']] = write_pck([
            (name, source_image if name == row['target_image'] else payload)
            for name, payload in target_entries])
    thumb_plan = release['native_thumbnails']
    entries = unique_pck(native.read(thumb_plan['package']))
    images = dict(entries)
    for target, source in thumb_plan['replacements'].items():
        if target not in images or source not in images or webp_dimensions(images[source]) != (256, 128):
            raise ValueError('A native gallery preview was not found or has unexpected dimensions')
    replacements['data_en.bin'][thumb_plan['package']] = write_pck([
        (name, images[thumb_plan['replacements'][name]] if name in thumb_plan['replacements'] else payload)
        for name, payload in entries])
    output.mkdir(parents=True, exist_ok=True)
    package = {'name': 'Riviera Original Art Restoration', 'version': release.get('version'),
               'game_build_id': release.get('tested_build'), 'files': {}}
    checks = []
    for filename, original in originals.items():
        destination = output / filename
        destination.write_bytes(original.rebuild(replacements[filename]))
        candidate = Archive(destination)
        if original.files.keys() != candidate.files.keys():
            raise RuntimeError('Built archive changed the file inventory: ' + filename)
        preserved = 0
        for path in original.files:
            if path in replacements[filename]:
                if candidate.read(path) != replacements[filename][path]:
                    raise RuntimeError('Built artwork failed its readback check: ' + path)
                if filename == 'data_en.bin':
                    before = unique_pck(original.read(path))
                    after = unique_pck(candidate.read(path))
                    if [name for name, _ in before] != [name for name, _ in after]:
                        raise RuntimeError('A native package changed its entry list')
                    allowed = ({row['target_image'] for row in release['native_cgs'] if row['target_package'] == path}
                               if path != thumb_plan['package'] else set(thumb_plan['replacements']))
                    for (name, old), (_, new) in zip(before, after):
                        if name not in allowed and old != new:
                            raise RuntimeError('An unrelated CG caption or gallery entry changed: ' + name)
            else:
                if original.stored(path) != candidate.stored(path):
                    raise RuntimeError('An unrelated archive resource changed: ' + path)
                preserved += 1
        original_hash = mod_manager.digest(sources[filename])
        if original_hash != release['archives'][filename]['original_sha256']:
            raise RuntimeError('An original archive changed during preparation')
        actual_hash = sha256(candidate.blob)
        package['files'][filename] = {'original_sha256': original_hash, 'modded_sha256': actual_hash}
        checks.append({'archive': filename, 'replacement_count': len(replacements[filename]),
                       'unchanged_payloads': preserved, 'readback_verified': True,
                       'expected_binary_hash_matches': actual_hash == release['archives'][filename]['expected_modded_sha256']})
    (output / 'package.json').write_text(json.dumps(package, indent=2), encoding='utf-8')
    report = {'version': release.get('version'), 'archives': checks,
              'portrait_resources': len(portraits), 'native_cgs': 4, 'native_thumbnails': 4,
              'save_data_modified': False, 'gallery_unlocks_modified': False}
    (output / 'build_verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def choose_game(explicit=None, interactive=True, input_fn=input):
    if explicit is not None:
        game = Path(explicit).expanduser().resolve()
        if not steam_paths.is_game_folder(game):
            raise ValueError('Select the Riviera game folder containing Riviera.exe and assets')
        return game
    choices = steam_paths.discover_games()
    if len(choices) == 1:
        return choices[0]
    if not interactive:
        raise ValueError('Could not select one Riviera installation automatically; use --game PATH')
    if choices:
        print('More than one Riviera installation was found:')
        for number, path in enumerate(choices, 1):
            print(f'  {number}. {path}')
    answer = input_fn('Enter the Riviera game-folder path' + (' or its number' if choices else '') + ': ').strip().strip('"')
    if choices and answer.isdigit() and 1 <= int(answer) <= len(choices):
        return choices[int(answer) - 1]
    if not answer:
        raise ValueError('No game folder selected; use --game PATH')
    return choose_game(answer, interactive=False)


def run_install(game, release, portraits_zip=None, output=None, running_check=mod_manager.game_running,
                adjacent=HERE, opener=None):
    validate_release(release)
    if running_check():
        raise RuntimeError('Close Riviera before installing or restoring the artwork mod')
    if not steam_paths.is_game_folder(game):
        raise ValueError('Select the Riviera game folder containing Riviera.exe and assets')
    find_originals(game, release)
    if output is None:
        with tempfile.TemporaryDirectory(prefix='riviera-original-art-') as temporary:
            return run_install(game, release, portraits_zip, Path(temporary), running_check, adjacent, opener)
    output = Path(output)
    if output.resolve() == Path(game).resolve() or output.resolve().is_relative_to(Path(game).resolve()):
        raise ValueError('The build folder must be outside the game folder')
    output.mkdir(parents=True, exist_ok=True)
    source = acquire_portraits(release, portraits_zip, output, adjacent=adjacent, opener=opener)
    build_package(game, release, source, output)
    return mod_manager.install(game, output, running_check=running_check)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'restore', 'build'), nargs='?', default='install')
    parser.add_argument('--game', type=Path, help='Riviera game folder; otherwise detected from Steam')
    parser.add_argument('--portraits-zip', type=Path, help='Offline HD portrait asset ZIP')
    parser.add_argument('--out', type=Path, help='Build/cache folder outside the game folder')
    args = parser.parse_args(argv)
    if sys.version_info < (3, 10):
        parser.error('Python 3.10 or newer is required')
    try:
        game = choose_game(args.game, interactive=sys.stdin.isatty())
        if args.action == 'restore':
            result = mod_manager.restore(game)
            print('Original Riviera artwork restored. Original backups were retained.')
        else:
            release = load_release(HERE / 'release_manifest.json')
            if args.action == 'build':
                output = args.out or HERE / 'build'
                if output.resolve() == game.resolve() or output.resolve().is_relative_to(game.resolve()):
                    raise ValueError('The build folder must be outside the game folder')
                output.mkdir(parents=True, exist_ok=True)
                source = acquire_portraits(release, args.portraits_zip, output)
                result = build_package(game, release, source, output)
                print('Built and verified the artwork package in ' + str(output.resolve()))
            else:
                result = run_install(game, release, args.portraits_zip, args.out)
                print('Original artwork restoration installed. Your save data was left unchanged.')
                print('Use Restore.cmd to restore the original artwork files.')
        return 0
    except KeyboardInterrupt:
        print('\nCancelled.', file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, urllib.error.URLError) as error:
        print('Error: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
