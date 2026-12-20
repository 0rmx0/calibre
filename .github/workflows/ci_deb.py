import argparse
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
from pathlib import Path

INSTALL_ROOT = Path('/opt/calibre-ci')
DEPENDENCIES = (
    'libc6 (>= 2.39)',
    'libstdc++6 (>= 13.2)',
    'libegl1',
    'libopengl0',
    'libgl1',
    'libglx0',
    'libfreetype6 (>= 2.11)',
    'libfontconfig1',
    'libdbus-1-3',
    'libpcre2-8-0',
    'libxkbcommon0',
    'libxkbcommon-x11-0',
    'libx11-6',
    'libx11-xcb1',
    'libxcb1',
    'libxcb-cursor0',
    'libxcb-dri3-0',
    'libxcb-glx0',
    'libxcb-icccm4',
    'libxcb-image0',
    'libxcb-keysyms1',
    'libxcb-randr0',
    'libxcb-render0',
    'libxcb-render-util0',
    'libxcb-shape0',
    'libxcb-shm0',
    'libxcb-sync1',
    'libxcb-util1',
    'libxcb-xfixes0',
    'libxcb-xkb1',
    'libice6',
    'libsm6',
    'libxcomposite1',
    'libxdamage1',
    'libxext6',
    'libxfixes3',
    'libxrandr2',
    'libxtst6',
    'libxkbfile1',
    'libnss3',
    'libgbm1',
    'libasound2t64',
    'libudev1',
    'libwayland-client0',
    'libwayland-cursor0',
    'libwayland-egl1',
    'hicolor-icon-theme',
)


def write_launcher(path: Path, executable: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'''#!/bin/sh
if [ -z "$CALIBRE_CONFIG_DIRECTORY" ]; then
    CALIBRE_CONFIG_DIRECTORY="$HOME/.config/calibre-ci"
fi
export CALIBRE_CONFIG_DIRECTORY
exec {INSTALL_ROOT}/{executable} "$@"
''',
        encoding='utf-8',
    )
    path.chmod(0o755)


def install_icon(payload_root: Path, package_root: Path) -> None:
    source = payload_root / 'resources' / 'images' / 'lt.png'
    with source.open('rb') as f:
        header = f.read(24)
    if header[:8] != b'\x89PNG\r\n\x1a\n':
        raise SystemExit(f'Invalid calibre icon: {source}')
    width, height = struct.unpack('>II', header[16:24])
    destination = package_root / 'usr' / 'share' / 'icons' / 'hicolor' / f'{width}x{height}' / 'apps' / 'calibre-ci.png'
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def write_desktop_file(package_root: Path) -> None:
    destination = package_root / 'usr' / 'share' / 'applications' / 'calibre-ci.desktop'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        '''[Desktop Entry]
Version=1.0
Type=Application
Name=calibre (CI build)
GenericName=E-book library management
Comment=Unofficial calibre build from a Git branch
TryExec=calibre-ci
Exec=calibre-ci --detach %U
Icon=calibre-ci
Categories=Office;
Keywords=epub;ebook;manager;
''',
        encoding='utf-8',
    )


def build_deb(tarball: Path, output_dir: Path) -> Path:
    os.umask(0o022)
    match = re.fullmatch(r'calibre-(\d+\.\d+\.\d+)-x86_64\.txz', tarball.name)
    if match is None:
        raise SystemExit(f'Unexpected Linux tarball name: {tarball.name}')
    version = match.group(1)
    commit = re.sub(r'[^A-Za-z0-9]', '', os.environ.get('GITHUB_SHA', 'local'))[:8] or 'local'
    deb_version = f'{version}+ci.{commit}'
    source = os.environ.get('GITHUB_REPOSITORY', 'local/calibre').replace('\n', ' ')

    with tempfile.TemporaryDirectory(prefix='calibre-ci-deb-') as tmp:
        package_root = Path(tmp) / 'root'
        payload_root = package_root / str(INSTALL_ROOT).lstrip('/')
        payload_root.mkdir(parents=True)
        subprocess.run(['tar', '-xJf', str(tarball), '-C', str(payload_root)], check=True)
        for executable in ('calibre', 'calibre-debug'):
            if not (payload_root / executable).is_file():
                raise SystemExit(f'The tarball does not contain {executable}')

        write_launcher(package_root / 'usr' / 'bin' / 'calibre-ci', 'calibre')
        write_launcher(package_root / 'usr' / 'bin' / 'calibre-ci-debug', 'calibre-debug')
        install_icon(payload_root, package_root)
        write_desktop_file(package_root)
        for path in package_root.rglob('*'):
            if not path.is_symlink():
                path.chmod(stat.S_IMODE(path.stat().st_mode) & ~0o022)

        installed_size = sum(path.stat().st_size for path in package_root.rglob('*') if path.is_file() and not path.is_symlink()) // 1024
        formatted_dependencies = ',\n '.join(DEPENDENCIES)
        control_dir = package_root / 'DEBIAN'
        control_dir.mkdir()
        (control_dir / 'control').write_text(
            f'''Package: calibre-ci
Version: {deb_version}
Architecture: amd64
Maintainer: GitHub Actions <noreply@github.com>
Installed-Size: {installed_size}
Depends: {formatted_dependencies}
Section: graphics
Priority: optional
Description: calibre CI build (unofficial, unsigned)
 Built from {source} at commit {commit} on Ubuntu 24.04.
 Run calibre-ci or calibre-ci-debug after installation. Files are installed
 in /opt/calibre-ci and configuration defaults to ~/.config/calibre-ci.
 This package is not signed or supported by the calibre project.
''',
            encoding='utf-8',
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(package_root), str(output_dir)], check=True)

    result = output_dir / f'calibre-ci_{deb_version}_amd64.deb'
    if not result.is_file():
        raise SystemExit(f'dpkg-deb did not create the expected file: {result}')
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description='Package a calibre Linux tarball as an isolated, unofficial .deb')
    parser.add_argument('--tarball', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    result = build_deb(args.tarball.resolve(), args.output_dir.resolve())
    print(result)


if __name__ == '__main__':
    main()
