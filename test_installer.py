"""Offline tests using disposable synthetic games, never a real installation.

Run: python -m unittest -v test_installer
"""
from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import warnings
import zipfile
import zlib

import installer
import mod_manager
from pc_tools import Archive, crypt, read_pck, write_pck
import steam_paths


def webp(width, height, label=b'fixture'):
    # Sufficient RIFF/VP8L metadata to test the stdlib dimension reader. These
    # synthetic test resources are not intended for display or redistribution.
    bits = (width-1) | ((height-1) << 14) | (1 << 28)
    body = b'\x2f' + struct.pack('<I', bits) + label
    chunk = b'VP8L' + struct.pack('<I', len(body)) + body + bytes(len(body) & 1)
    return b'RIFF' + struct.pack('<I', 4+len(chunk)) + b'WEBP' + chunk


def container(files):
    tree = {}
    for path, data in files.items():
        parts = path.split('/')
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = data
    if len(tree) != 1:
        raise ValueError('Fixture expects one root')
    root_name, root = next(iter(tree.items()))
    nodes = [{'name': root_name, 'value': root}]
    cursor = 0
    while cursor < len(nodes):
        node = nodes[cursor]
        value = node['value']
        if isinstance(value, dict):
            node['info'] = 0x80000000 | len(value)
            node['position'] = len(nodes)*12
            nodes.extend({'name': name, 'value': child} for name, child in value.items())
        cursor += 1
    names, entries, data = bytearray(), [], bytearray()
    for node in nodes:
        name_offset = len(names)
        names.extend(node['name'].encode()+b'\0')
        if isinstance(node['value'], bytes):
            data.extend(bytes((-len(data)) % 4))
            position = len(data)
            encrypted = crypt(node['value'], node['name'])
            data.extend(encrypted)
            info = len(encrypted)
        else:
            position, info = node['position'], node['info']
        entries.append(struct.pack('<III', name_offset, info, position))
    data.extend(bytes((-len(data)) % 4))
    index = struct.pack('<II', len(entries)*12, len(names)) + b''.join(entries) + names
    header = struct.pack('<I', len(index)) + zlib.compress(index)
    header += bytes((-len(header)) % 4)
    header = crypt(header, 'InfoData')
    return struct.pack('<II', len(header), len(data)) + header + data


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='riviera-installer-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root/'game'
        self.assets = self.game/'assets'
        self.assets.mkdir(parents=True)
        (self.game/'Riviera.exe').write_bytes(b'fixture, never executed')
        saves = self.game/'SaveData'
        saves.mkdir()
        (saves/'save.bin').write_bytes(b'user progress remains intact')
        (saves/'unlocks.bin').write_bytes(b'gallery unlocks remain intact')
        self.portraits = {}
        original = {'data/other.bin': b'untargeted data'}
        for index in range(31):
            for group, size in (('bustup', (8,12)), ('bustup_s',(4,6))):
                path = f'data/{group}/{1000+index}.webp'
                original[path] = webp(*size, label=b'original'+str(index).encode())
                self.portraits[path] = webp(*size, label=b'portrait'+str(index).encode())
        english = {'data/event/untouched.bin': b'untouched script'}
        for name in ('e_11','e_15','e_psp_13','e_psp_14','e_psp_15','e_psp_16'):
            english['data/event/'+name+'.pck'] = write_pck([
                (name+'.webp', webp(1920,1280,name.encode())),
                ('caption_en.webp',b'unchanged English caption '+name.encode()),
                ('caption_ja.webp',b'unchanged Japanese caption '+name.encode())])
        thumbnails = list(installer.THUMB_PLAN) + list(set(installer.THUMB_PLAN.values())) + ['ext01/other.webp']
        english['data/event/extra.pck'] = write_pck([(name,webp(256,128,name.encode())) for name in thumbnails])
        self.original = {'data.bin': container(original), 'data_en.bin': container(english)}
        for name,data in self.original.items():
            (self.assets/name).write_bytes(data)
        self.release = {
            'format':1,'version':'1.0.0','repository':'CmdrFemShep/riviera-original-art-restoration',
            'tested_build':'fixture',
            'archives':{name:{'original_sha256':installer.sha256(data),
                              'expected_modded_sha256':'0'*64} for name,data in self.original.items()},
            'portraits':{'asset_name':'portraits.zip',
                         'download_url':'https://github.com/CmdrFemShep/riviera-original-art-restoration/releases/download/v1.0.0/portraits.zip',
                         'sha256':'0'*64,'files':[]},
            'native_cgs':[{'target_package':target,'target_image':values[0],
                           'source_package':values[1],'source_image':values[2]}
                          for target,values in installer.CG_PLAN.items()],
            'native_thumbnails':{'package':'data/event/extra.pck','replacements':dict(installer.THUMB_PLAN)}}
        self.zip_path = self.root/'portraits.zip'
        self.write_assets()
        self.output = self.root/'build'

    def write_assets(self, extra=None, duplicate=False):
        records = []
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with zipfile.ZipFile(self.zip_path,'w',compression=zipfile.ZIP_DEFLATED) as archive:
                for path,payload in self.portraits.items():
                    member = 'portraits/'+path
                    archive.writestr(member,payload)
                    records.append({'path':path,'zip_path':member,'sha256':installer.sha256(payload)})
                if extra:
                    archive.writestr(*extra)
                if duplicate:
                    record=records[0]
                    archive.writestr(record['zip_path'],self.portraits[record['path']])
        self.release['portraits']['files'] = records
        self.release['portraits']['sha256'] = mod_manager.digest(self.zip_path)

    def game_tree(self):
        return {str(path.relative_to(self.game)):path.read_bytes()
                for path in self.game.rglob('*') if path.is_file()}

    def install(self, running=False):
        return installer.run_install(self.game,self.release,self.zip_path,self.output,
                                     running_check=lambda:running)

    def test_build_preserves_saves_and_native_siblings(self):
        before=self.game_tree()
        report=installer.build_package(self.game,self.release,self.zip_path,self.output)
        self.assertEqual(self.game_tree(),before)
        self.assertEqual(report['portrait_resources'],62)
        self.assertFalse(any(row['expected_binary_hash_matches'] for row in report['archives']))
        old=Archive(self.assets/'data_en.bin')
        new=Archive(self.output/'data_en.bin')
        for target,(image,source,source_image) in installer.CG_PLAN.items():
            original=dict(read_pck(old.read(target)))
            candidate=dict(read_pck(new.read(target)))
            source_bytes=dict(read_pck(old.read(source)))[source_image]
            self.assertEqual(candidate[image],source_bytes)
            for name,payload in original.items():
                if name!=image:self.assertEqual(candidate[name],payload)
        old_thumbs=dict(read_pck(old.read('data/event/extra.pck')))
        new_thumbs=dict(read_pck(new.read('data/event/extra.pck')))
        for name,payload in old_thumbs.items():
            self.assertEqual(new_thumbs[name],old_thumbs[installer.THUMB_PLAN[name]]
                             if name in installer.THUMB_PLAN else payload)

    def test_install_restore_and_reinstall_keep_actual_originals(self):
        self.install()
        backup=self.assets/mod_manager.BACKUP_NAME
        for name,payload in self.original.items():self.assertEqual((backup/name).read_bytes(),payload)
        self.install()
        mod_manager.restore(self.game,running_check=lambda:False)
        for name,payload in self.original.items():self.assertEqual((self.assets/name).read_bytes(),payload)
        self.install()
        self.assertEqual((self.game/'SaveData/save.bin').read_bytes(),b'user progress remains intact')
        self.assertEqual((self.game/'SaveData/unlocks.bin').read_bytes(),b'gallery unlocks remain intact')

    def test_upgrade_uses_verified_original_backups(self):
        self.install()
        self.portraits={path:data+b'' for path,data in self.portraits.items()}
        first=next(iter(self.portraits))
        self.portraits[first]=webp(8,12,b'new version')
        self.write_assets()
        self.install()
        backup=self.assets/mod_manager.BACKUP_NAME
        for name,payload in self.original.items():self.assertEqual((backup/name).read_bytes(),payload)
        mod_manager.restore(self.game,running_check=lambda:False)
        for name,payload in self.original.items():self.assertEqual((self.assets/name).read_bytes(),payload)

    def test_game_running_rejection_without_game_writes(self):
        before=self.game_tree()
        with self.assertRaisesRegex(RuntimeError,'Close Riviera'):self.install(running=True)
        self.assertEqual(self.game_tree(),before)

    def test_bad_zip_hash_rejects_without_game_writes(self):
        self.zip_path.write_bytes(b'corrupted download')
        before=self.game_tree()
        with self.assertRaisesRegex(RuntimeError,'ZIP integrity'):self.install()
        self.assertEqual(self.game_tree(),before)

    def test_unknown_game_build_rejects_before_download(self):
        (self.assets/'data.bin').write_bytes(b'another game version')
        before=self.game_tree()
        with mock.patch.object(installer,'download_portraits',side_effect=AssertionError('must not download')):
            with self.assertRaisesRegex(RuntimeError,'tested Steam build'):self.install()
        self.assertEqual(self.game_tree(),before)

    def test_corrupt_original_backup_rejects_without_game_writes(self):
        self.install()
        (self.assets/mod_manager.BACKUP_NAME/'data.bin').write_bytes(b'corrupt backup')
        before=self.game_tree()
        with self.assertRaisesRegex(RuntimeError,'verified original backup'):self.install()
        self.assertEqual(self.game_tree(),before)

    def test_foreign_post_install_change_is_not_overwritten(self):
        self.install()
        (self.assets/'data.bin').write_bytes(b'foreign mod')
        before=self.game_tree()
        with self.assertRaisesRegex(RuntimeError,'changed after installation'):self.install()
        self.assertEqual(self.game_tree(),before)

    def test_install_failure_rolls_back_both_archives(self):
        before=self.game_tree()
        original_copy=mod_manager.atomic_copy
        armed=True
        def failure(source,target):
            nonlocal armed
            target=Path(target)
            if armed and target.parent==self.assets and target.name=='data_en.bin':
                armed=False
                original_copy(source,target)
                raise OSError('injected second archive failure')
            return original_copy(source,target)
        with mock.patch.object(mod_manager,'atomic_copy',side_effect=failure):
            with self.assertRaisesRegex(OSError,'injected'):self.install()
        for name,payload in self.original.items():self.assertEqual((self.assets/name).read_bytes(),payload)
        self.assertEqual((self.game/'SaveData/save.bin').read_bytes(),before[str(Path('SaveData')/'save.bin')])

    def test_restore_failure_rolls_back_both_archives(self):
        self.install()
        before=self.game_tree()
        original_copy=mod_manager.atomic_copy
        armed=True
        def failure(source,target):
            nonlocal armed
            target=Path(target)
            if armed and target.parent==self.assets and target.name=='data_en.bin':
                armed=False
                original_copy(source,target)
                raise OSError('injected restore failure')
            return original_copy(source,target)
        with mock.patch.object(mod_manager,'atomic_copy',side_effect=failure):
            with self.assertRaisesRegex(OSError,'injected'):
                mod_manager.restore(self.game,running_check=lambda:False)
        self.assertEqual(self.game_tree(),before)

    def test_unlisted_traversal_zip_member_is_never_extracted(self):
        self.write_assets(extra=('../../escaped.txt',b'do not extract'))
        installer.build_package(self.game,self.release,self.zip_path,self.output)
        self.assertFalse((self.root/'escaped.txt').exists())
        self.assertFalse((self.output/'escaped.txt').exists())

    def test_duplicate_zip_member_rejected(self):
        self.write_assets(duplicate=True)
        with self.assertRaisesRegex(RuntimeError,'duplicated member'):
            installer.read_portraits(self.release,self.zip_path)

    def test_resource_hash_rejected(self):
        self.release['portraits']['files'][0]['sha256']='0'*64
        with self.assertRaisesRegex(RuntimeError,'resource integrity'):
            installer.read_portraits(self.release,self.zip_path)

    def test_canvas_mismatch_rejected(self):
        first=next(iter(self.portraits))
        self.portraits[first]=webp(99,12,b'wrong canvas')
        self.write_assets()
        with self.assertRaisesRegex(ValueError,'canvas'):
            installer.build_package(self.game,self.release,self.zip_path,self.output)

    def test_manifest_paths_and_plan_rejected(self):
        variants=[]
        bad=copy.deepcopy(self.release);bad['portraits']['files'][0]['path']='SaveData/save.bin';variants.append(bad)
        bad=copy.deepcopy(self.release);bad['portraits']['files'][0]['zip_path']='../../escape';variants.append(bad)
        bad=copy.deepcopy(self.release);bad['portraits']['files']=bad['portraits']['files'][:-1];variants.append(bad)
        bad=copy.deepcopy(self.release);bad['native_cgs'][0]['target_package']='SaveData/unlocks';variants.append(bad)
        bad=copy.deepcopy(self.release);bad['portraits']['download_url']='http://github.com/unsafe';variants.append(bad)
        for bad in variants:
            with self.subTest(manifest=bad):
                with self.assertRaises(ValueError):installer.validate_release(bad)

    def test_game_folder_cannot_be_used_as_build_cache(self):
        before=self.game_tree()
        with self.assertRaisesRegex(ValueError,'outside the game'):
            installer.build_package(self.game,self.release,self.zip_path,self.assets)
        self.assertEqual(self.game_tree(),before)

    def test_adjacent_asset_zip_works_offline(self):
        with mock.patch.object(installer,'download_portraits',side_effect=AssertionError('offline')):
            found=installer.acquire_portraits(self.release,None,self.output,adjacent=self.root)
        self.assertEqual(found,self.zip_path)

    def test_download_is_sha_verified_and_does_not_keep_bad_data(self):
        payload=self.zip_path.read_bytes()
        opener=SimpleNamespace(open=lambda request,timeout:io.BytesIO(payload))
        result=installer.download_portraits(self.release,self.output/'download.zip',opener=opener)
        self.assertEqual(result.read_bytes(),payload)
        bad=SimpleNamespace(open=lambda request,timeout:io.BytesIO(b'bad download'))
        target=self.output/'bad.zip'
        with self.assertRaisesRegex(RuntimeError,'ZIP integrity'):
            installer.download_portraits(self.release,target,opener=bad)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.output.glob('.portrait-download-*')),[])

    def test_discovery_selection_and_prompt(self):
        with mock.patch.object(steam_paths,'discover_games',return_value=[self.game]):
            self.assertEqual(installer.choose_game(),self.game)
        with mock.patch.object(steam_paths,'discover_games',return_value=[self.game,self.root/'other']):
            with self.assertRaisesRegex(ValueError,'--game'):
                installer.choose_game(interactive=False)
            self.assertEqual(installer.choose_game(input_fn=lambda question:'1'),self.game)
        with mock.patch.object(steam_paths,'discover_games',return_value=[]):
            self.assertEqual(installer.choose_game(input_fn=lambda question:'"'+str(self.game)+'"'),self.game)

    def test_steam_library_vdf_and_manifest_discovery(self):
        steam=self.root/'Steam'
        library=self.root/'Library'
        (steam/'steamapps').mkdir(parents=True)
        (library/'steamapps/common').mkdir(parents=True)
        game=library/'steamapps/common/Custom Riviera Folder'
        game.mkdir()
        (game/'assets').mkdir()
        for file in ('Riviera.exe','assets/data.bin','assets/data_en.bin'):(game/file).write_bytes(b'fixture')
        escaped=str(library).replace('\\','\\\\')
        (steam/'steamapps/libraryfolders.vdf').write_text('"libraryfolders" { "1" { "path" "'+escaped+'" } }')
        (library/'steamapps/appmanifest_2891280.acf').write_text('"AppState" { "installdir" "Custom Riviera Folder" }')
        self.assertEqual(steam_paths.discover_games([steam],include_defaults=False),[game.resolve()])


if __name__=='__main__':
    unittest.main(verbosity=2)
