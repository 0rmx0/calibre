import os
import runpy
import sys
import types

ROOT = os.path.abspath(os.environ['BYPY_ROOT'])
os.environ['BYPY_ROOT'] = ROOT
sys.path.insert(0, os.path.join(ROOT, 'bypy'))

from bypy import constants, main, utils


def keep_installed_dependencies(*args: object, **kwargs: object) -> None:
    pass


def preserve_code_signing_certificates() -> None:
    pass


def no_shell(*args: object, **kwargs: object) -> int:
    print('Interactive shell disabled for CI packaging', file=sys.stderr)
    return 1


def skip_portable_build(env: object) -> None:
    pass


# The official CI dependency bundle is already installed. bypy's normal init
# would erase it and reinstall from a package cache that hosted runners lack.
main.init_env = keep_installed_dependencies
main.delete_code_signing_certs = preserve_code_signing_certificates
main.run_shell = utils.run_shell = no_shell
# Only the outer driver's optional host fstrim is disabled. The platform
# modules still detect the real operating system.
main.islinux = False

if constants.islinux:
    prefix = constants.PREFIX
    default_pc_path = os.path.join(prefix, 'lib', 'pkgconfig')
    configured_pc_path = os.environ.get('PKG_CONFIG_PATH', '')
    constants.worker_env['PKG_CONFIG_PATH'] = os.pathsep.join(
        dict.fromkeys(
            filter(
                None,
                (
                    configured_pc_path,
                    default_pc_path,
                    os.path.join(prefix, 'ffmpeg', 'lib', 'pkgconfig'),
                ),
            )
        )
    )

if constants.iswindows:
    prefix = constants.PREFIX
    os.environ.update(
        SW=prefix,
        QMAKE=os.path.join(prefix, 'qt', 'bin', 'qmake'),
        CALIBRE_QT_PREFIX=os.path.join(prefix, 'qt'),
        CI='true',
        OPENSSL_MODULES=os.path.join(prefix, 'lib', 'ossl-modules'),
        PIPER_TTS_DIR=os.path.join(prefix, 'piper'),
        CALIBRE_ESPEAK_DATA_DIR=os.path.join(prefix, 'share', 'espeak-ng-data'),
        MESA=os.environ.get('MESA', r'C:\mesa'),
    )
    bundle_paths = (
        os.path.join(prefix, 'private', 'python', 'bin'),
        os.path.join(prefix, 'private', 'python', 'Lib', 'site-packages', 'pywin32_system32'),
        constants.BIN,
        os.path.join(prefix, 'qt', 'bin'),
        r'C:\Windows\System32',
    )
    os.environ['PATH'] = os.pathsep.join((*bundle_paths, os.environ.get('PATH', '')))
    constants.worker_env['PATH'] = os.pathsep.join((*bundle_paths, constants.worker_env.get('PATH', '')))
    os.makedirs(r'C:\t\t', exist_ok=True)

    # The portable launchers call the signing service unconditionally. This CI
    # build produces only the unsigned MSI, so omit both portable build steps.
    original_run_path = runpy.run_path
    packaging_path = os.path.normcase(os.path.abspath(os.path.join(constants.SRC, 'bypy', constants.OS_NAME)))

    def run_path(path: str, *args: object, **kwargs: object) -> dict[str, object]:
        if os.path.normcase(os.path.abspath(path)) == packaging_path and kwargs.get('run_name') == '__main__':
            kwargs['run_name'] = 'calibre_ci_package'
            namespace = original_run_path(path, *args, **kwargs)
            entry_point = namespace['main']
            packaging_globals = entry_point.__globals__
            packaging_globals['build_portable'] = skip_portable_build
            packaging_globals['build_portable_installer'] = skip_portable_build

            # The packaging script takes the first CRT match. Hosted runners
            # can contain several versions, so return the newest first.
            real_glob = packaging_globals['glob'].glob

            def glob_with_latest_crt(pattern: str, *args: object, **kwargs: object) -> list[str]:
                matches = real_glob(pattern, *args, **kwargs)
                if matches and os.path.basename(pattern) == '*.CRT':
                    def version(path: str) -> tuple[int, ...]:
                        version_dir = os.path.dirname(os.path.dirname(path))
                        return tuple(int(x) for x in os.path.basename(version_dir).split('.'))

                    matches.sort(key=version, reverse=True)
                    print('Using Visual Studio CRT:', matches[0])
                return matches

            packaging_globals['glob'] = types.SimpleNamespace(glob=glob_with_latest_crt)
            entry_point()
            return namespace
        return original_run_path(path, *args, **kwargs)

    main.runpy.run_path = run_path

args = sys.argv[1:]
if '--sign-installers' in args or '--notarize' in args:
    raise SystemExit('CI packaging is unsigned; signing options are not supported')
if '--non-interactive' not in args:
    args.append('--non-interactive')
main.global_main(['bypy', 'program', *args])
