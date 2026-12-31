"""Build the deterministic Mental Omega APWorld on any desktop platform."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ARCHIPELAGO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ARCHIPELAGO_DIR.parent
MODULE_NAME = 'mental_omega'
SOURCE_DIR = ARCHIPELAGO_DIR / 'APWorld' / MODULE_NAME
FIXED_TIMESTAMP = (2000, 1, 1, 0, 0, 0)


def archive_info(name: str) -> ZipInfo:
    info = ZipInfo(name, FIXED_TIMESTAMP)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    return info


def build(output_directory: Path) -> Path:
    sys.path.insert(0, str(PROJECT_ROOT))
    from Archipelago.generate_catalogue import main as generate_catalogue
    from Archipelago.bundle_generation import generation_files
    from Archipelago.mission_catalogue import generation_missions
    from randomizer.core.version import release_versions

    manifest_path = SOURCE_DIR / 'archipelago.json'
    if not manifest_path.is_file():
        raise FileNotFoundError(f'APWorld manifest not found: {manifest_path}')
    versions = release_versions()

    generate_catalogue()
    catalogue = json.loads((SOURCE_DIR / 'catalogue.json').read_text(encoding='utf-8'))
    options_tree = ast.parse((SOURCE_DIR / 'options.py').read_text(encoding='utf-8'))
    mission_goal = next(
        node for node in options_tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'MissionGoal'
    )
    maximum_missions = next(
        ast.literal_eval(node.value) for node in mission_goal.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'range_end'
                for target in node.targets)
    )
    pool_sizes = [sum(mission['code'].startswith('COOP_') == coop
                      for mission in catalogue['missions']) for coop in (False, True)]
    if not all(pool_sizes) or maximum_missions != max(pool_sizes):
        raise ValueError('MissionGoal.range_end must match the nonempty mission catalogue.')
    bundled_files = generation_files()
    missions_data = json.dumps(
        generation_missions(), sort_keys=True,
    ).encode('utf-8')
    output_directory = output_directory.resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / f'{MODULE_NAME}.apworld'

    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest.update({
        'minimum_ap_version': versions['archipelago_version'],
        'world_version': '.'.join((versions['apworld_version'].split('.') + ['0', '0'])[:3]),
        # AP 0.6.8 reads format 7; this archive needs no format 8 features.
        'compatible_version': 7,
        'version': versions['apworld_container_version'],
        'maximum_ap_version': versions['archipelago_version'],
    })
    manifest_data = json.dumps(
        manifest,
        ensure_ascii=False,
        separators=(',', ':'),
    ).encode('utf-8')

    files = sorted(
        path for path in SOURCE_DIR.rglob('*')
        if path.is_file()
        and path != manifest_path
        and path.name != '_generated_version.py'
        and path.suffix != '.pyc'
        and '__pycache__' not in path.parts
    )
    generated_version_data = (
        '"""Generated from randomizer.core.version; do not edit."""\n\n'
        f'RANDOMIZER_VERSION = {versions["app_version"]!r}\n'
    ).encode('utf-8')
    with ZipFile(output_path, 'w') as archive:
        for source in files:
            relative = source.relative_to(SOURCE_DIR).as_posix()
            archive.writestr(
                archive_info(f'{MODULE_NAME}/{relative}'),
                source.read_bytes(),
            )
        for name, data in bundled_files:
            archive.writestr(archive_info(name), data)
        archive.writestr(
            archive_info(f'{MODULE_NAME}/generation_missions.json'),
            missions_data,
        )
        archive.writestr(
            archive_info(f'{MODULE_NAME}/generation_coop_missions.json'),
            json.dumps(generation_missions(coop=True), sort_keys=True).encode('utf-8'),
        )
        archive.writestr(
            archive_info(f'{MODULE_NAME}/archipelago.json'),
            manifest_data,
        )
        archive.writestr(
            archive_info(f'{MODULE_NAME}/_generated_version.py'),
            generated_version_data,
        )

    print(output_path)
    return output_path


def verify_checked_in(rebuilt: Path) -> None:
    checked_in = ARCHIPELAGO_DIR / f'{MODULE_NAME}.apworld'
    with ZipFile(checked_in) as current, ZipFile(rebuilt) as generated:
        current_names = current.namelist()
        generated_names = generated.namelist()
        names = set(current_names)
        if (len(names) != len(current_names) or len(names) != len(generated_names)
                or names != set(generated_names)):
            raise ValueError(f'{checked_in.name} has an outdated or duplicate member list.')
        for name in sorted(names):
            old = current.read(name)
            new = generated.read(name)
            # Windows checkouts can use CRLF in bundled text files.
            if Path(name).suffix in {'.json', '.md', '.py'}:
                old = old.replace(b'\r\n', b'\n')
                new = new.replace(b'\r\n', b'\n')
            if old == new:
                continue
            if "/_vendor/" in name and name.endswith(".py"):
                # Vendored code can use different formatting while still
                # matching the exact syntax tree produced by the build.
                if ast.dump(ast.parse(old)) == ast.dump(ast.parse(new)):
                    continue
            raise ValueError(f'{checked_in.name} is stale: {name}')
    print(f'{checked_in.name} matches the source build.')


def main() -> int:
    parser = argparse.ArgumentParser()
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        '--output-directory',
        type=Path,
        default=ARCHIPELAGO_DIR,
    )
    output.add_argument(
        '--verify-checked-in', action='store_true',
        help='Rebuild in a temporary directory and verify the tracked APWorld contents.',
    )
    arguments = parser.parse_args()
    if arguments.verify_checked_in:
        with TemporaryDirectory(prefix=f'{MODULE_NAME}-apworld-check-') as temporary:
            try:
                verify_checked_in(build(Path(temporary)))
            except (OSError, ValueError) as error:
                parser.error(f'{error}. Rebuild and commit Archipelago/{MODULE_NAME}.apworld.')
        return 0
    build(arguments.output_directory)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
