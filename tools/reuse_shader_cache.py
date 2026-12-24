"""Copy caches from a completed compatible run, never share writable cache files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import tempfile
import time

MARKER = 'shader-cache-identity.json'
COMPLETE = 'shader-cache-complete'
TRIAL_COMPLETE = 'shader-cache-trial-complete'
SETTINGS = ('BB_MSL_SAFE_MATH', 'BB_METAL_NATIVE_BOOT', 'BB_METAL_FRAME',
            'BB_POOL_SPLIT', 'BB_POOL_LAYOUT', 'BB_DIRECT_MEMORY_ACCESS',
            'BB_RENDER_RES', 'BB_OUTPUT_RES', 'BB_UPSCALER', 'BB_UPSCALE_PRESET',
            'BB_GC_BUDGET_MB', 'BB_RESIDENCY_SET', 'SOTC_METAL_INFLIGHT', 'SOTC_RENDER_VARIANT', 'SOTC_INDEX_REBASE', 'SOTC_INDIRECT_INDEX_REBASE', 'SOTC_INDIRECT_INDEX_SELECTIVE',
            'SOTC_TEST_REDUCTION_BARRIERS', 'SOTC_TEX_GATHER', 'SOTC_IDOL_TRACE')


def digest(path):
    with open(path, 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def identity(library, image, env):
    return dict(schema=1, library=digest(library), image=digest(image),
                system=platform.platform(), macos=platform.mac_ver()[0],
                settings={key: env.get(key) for key in SETTINGS},
                toggles=digest(env['BB_TOGGLE_FILE']) if env.get('BB_TOGGLE_FILE') else None)


def metal_inventory(cache, *, recipes_only=False):
    """Validate a whole database. Normal warm trials also require a Metal archive."""
    db = cache / 'CUSA08809-arm64-srt'
    metal = cache / 'metal-shadow'
    profile = db / 'profile.bin'
    archive = metal / 'pipelines.binaryarchive'
    if any(p.is_symlink() for p in (db, metal, profile, archive)):
        raise ValueError('Linked shader cache')
    if profile.stat().st_size != 88 or profile.read_bytes()[:16] != struct.pack('<4I', 0x42425043, 34, 11, 8):
        raise ValueError('Unexpected shader profile')
    if not recipes_only and (not archive.is_file() or archive.stat().st_size < 32 or
            (metal / 'pipelines.binaryarchive.loading').exists()):
        raise ValueError('Missing or interrupted Metal archive')
    with os.scandir(db) as files:
        names = [e.name for e in files if e.is_file(follow_symlinks=False)]
    keys, meta, spv = (sum(n.endswith(ext) for n in names) for ext in ('.key', '.meta', '.spv'))
    if not keys or not meta or meta != spv:
        raise ValueError('Incomplete shader database')
    return keys, meta


def verify_headers(cache):
    # The renderer still validates full keys, device compatibility and shader bodies.
    for path in (cache / 'CUSA08809-arm64-srt').iterdir():
        if path.suffix not in ('.key', '.meta', '.spv'):
            continue
        size = path.stat().st_size
        with path.open('rb') as stream:
            header = stream.read(16)
        if path.suffix == '.key':
            valid = size >= 16 and header[:8] in (struct.pack('<II', 8, 0), struct.pack('<II', 8, 1))
        elif path.suffix == '.meta':
            valid = (size > 24 and header[:8] == struct.pack('<II', 11, 34)
                     and path.stem == f'0x{int.from_bytes(header[8:16], "little"):016x}')
        else:
            valid = size >= 20 and size % 4 == 0 and header[:4] == struct.pack('<I', 0x07230203)
        if not valid:
            raise ValueError('Invalid shader cache header')


def ranked_snapshots(candidates, expected):
    ranked = []
    for done in candidates:
        cache = done.parent / 'cache'
        marker = done.parent / MARKER
        try:
            if (cache.is_symlink() or marker.is_symlink() or
                    json.loads(marker.read_text()) != expected):
                continue
            ranked.append((metal_inventory(cache), done.stat().st_mtime_ns, done))
        except (OSError, ValueError):
            continue
    return [done for _, _, done in sorted(ranked, reverse=True)]


def copy_snapshot(cache, staged):
    # Prefer independent copy-on-write files on APFS. Never use hard links.
    if platform.system() == 'Darwin':
        try:
            subprocess.run(['/bin/cp', '-cR', str(cache), str(staged)], check=True,
                           stderr=subprocess.PIPE)
            return 'cp-clone-requested'
        except (OSError, subprocess.CalledProcessError):
            if staged.exists():
                shutil.rmtree(staged)
    shutil.copytree(cache, staged, symlinks=True)
    return 'copy'


def recipe_snapshot(cache, staged):
    """Keep one shader database and text translations. Never carry driver binaries across builds."""
    db = 'CUSA08809-arm64-srt'
    metal = 'metal-shadow'
    keys, shaders = metal_inventory(cache, recipes_only=True)
    names = {db: {'.key', '.meta', '.spv'}, metal: {'.metal'}}
    staged.mkdir()
    for folder, suffixes in names.items():
        src = cache / folder
        if not src.is_dir() or src.is_symlink():
            raise ValueError('Missing shader directory')
        # Exclude incomplete driver archives and transient libraries before
        # staging. They can dwarf the portable inputs on a failed archive write.
        keep = set()
        skip = set()
        for f in src.iterdir():
            if f.is_symlink() or not f.is_file():
                raise ValueError('Unexpected shader entry')
            if f.suffix in suffixes or (folder == db and f.name == 'profile.bin'):
                keep.add(f.name)
            else:
                skip.add(f.name)
        target = staged / folder
        if skip:
            shutil.copytree(src, target, symlinks=True, ignore=lambda directory, files: set(files) - keep)
        else:
            copy_snapshot(src, target)
        entries = list(target.iterdir())
        if ({f.name for f in entries} != keep or
                any(f.is_symlink() or not f.is_file() for f in entries)):
            raise ValueError('Invalid staged shader entries')
    if (keys, shaders) != metal_inventory(staged, recipes_only=True):
        raise ValueError('Incomplete recipe copy')
    verify_headers(staged)
    return keys, shaders


def prepare(state, expected, policy='normal', *, recipes=False):
    if policy not in ('normal', 'cold', 'best', 'auto'):
        raise ValueError('Unknown shader cache policy')
    start = time.monotonic()
    state = Path(state).resolve(strict=True)
    destination = state / 'cache'
    if destination.exists() or destination.is_symlink():
        raise ValueError('Refusing to replace an existing run cache')
    (state / MARKER).write_text(json.dumps(expected, sort_keys=True) + '\n')
    if policy == 'cold':
        print('Shader cache: cold run; isolated application cache')
        return False
    pattern = 'game-state-*' if state.name.startswith('game-state-') else 'gpu-game-state-*'
    # Both policies validate the same snapshots. Only a warm benchmark requires a hit.
    ranked = policy in ('best', 'auto')
    markers = (COMPLETE, TRIAL_COMPLETE) if ranked else (COMPLETE,)
    candidates = sorted((p for name in markers for p in state.parent.glob(pattern + '/' + name)
                         if not p.parent.is_symlink() and not p.is_symlink() and p.is_file()),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    recipe_candidates = candidates if recipes and policy == 'auto' else ()
    if ranked:
        candidates = ranked_snapshots(candidates, expected)
    for done in candidates:
        previous = done.parent
        if previous == state or previous.is_symlink() or done.is_symlink():
            continue
        try:
            marker = previous / MARKER
            cache = previous / 'cache'
            if marker.is_symlink() or json.loads(marker.read_text()) != expected:
                continue
            if not cache.is_dir() or cache.is_symlink():
                continue
            # Only regular files/directories from a private completed cache.
            entries = list(cache.rglob('*'))
            if (not any(p.is_file() for p in entries) or
                    any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in entries)):
                continue
            # Publish only a complete copy. A failed transfer can fall back to a cold start.
            with tempfile.TemporaryDirectory(prefix='shader-copy-', dir=state) as temp:
                staged = Path(temp) / 'cache'
                if ranked:
                    method = copy_snapshot(cache, staged)
                else:
                    shutil.copytree(cache, staged, symlinks=True)
                if any(p.is_symlink() for p in staged.rglob('*')):
                    continue
                if ranked:
                    keys, shaders = metal_inventory(staged)
                    verify_headers(staged)
                if destination.exists() or destination.is_symlink():
                    raise ValueError('Refusing to replace an existing run cache')
                staged.rename(destination)
            print(f'Shader cache: copied compatible completed run {previous.name}; independent files')
            if ranked:
                print(f'Shader seed: keys={keys} shaders={shaders} method={method} '
                      f'prepare_ms={round((time.monotonic()-start)*1000)}')
            return True
        except (OSError, ValueError):
            # A partial copy must never be considered a valid seed.
            if destination.exists() or destination.is_symlink():
                raise
    # A missing archive is common on short runs. Give the native WarmUp path
    # a validated set of pipeline keys and shader inputs instead of loose blobs.
    for done in recipe_candidates:
        previous = done.parent
        marker = previous / MARKER
        cache = previous / 'cache'
        try:
            if previous == state or marker.is_symlink() or cache.is_symlink():
                continue
            identity_data = json.loads(marker.read_text())
            if identity_data != expected:
                continue
            with tempfile.TemporaryDirectory(prefix='shader-recipes-', dir=state) as temp:
                staged = Path(temp) / 'cache'
                keys, shaders = recipe_snapshot(cache, staged)
                if destination.exists() or destination.is_symlink():
                    raise ValueError('Refusing to replace an existing run cache')
                staged.rename(destination)
            print(f'Shader cache: copied compatible completed run {previous.name}; recipes only')
            print(f'Shader seed: keys={keys} shaders={shaders} method=recipes '
                  f'prepare_ms={round((time.monotonic()-start)*1000)}')
            return True
        except (OSError, ValueError):
            if destination.exists() or destination.is_symlink():
                raise
    if policy == 'best':
        raise ValueError('No hay una caché Metal compatible y completa para la prueba en caliente.')
    print('Shader cache: cold run; no compatible completed cache available')
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--library', type=Path)
    parser.add_argument('--image', type=Path)
    parser.add_argument('--complete', action='store_true')
    args = parser.parse_args()
    policy = os.environ.get('SOTC_SHADER_SEED', 'normal')
    if args.complete:
        if (args.state / MARKER).is_file():
            (args.state / (COMPLETE if policy == 'normal' else TRIAL_COMPLETE)).touch(exist_ok=False)
    else:
        if not args.library or not args.image:
            parser.error('--library and --image are required to prepare a cache')
        expected = identity(args.library, args.image, os.environ)
        recipes = policy == 'auto' and os.environ.get('SOTC_ORDERED_RECIPES') == '1'
        prepare(args.state, expected, policy, recipes=recipes)


if __name__ == '__main__':
    main()
