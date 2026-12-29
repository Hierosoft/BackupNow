from __future__ import print_function

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile

from logging import getLogger

logger = getLogger(__name__)

if sys.version_info.major >= 3:
    try:
        from tkinter import messagebox
    except ModuleNotFoundError:
        raise Exception("The rsync module requires the python3-tk"
                        " package to be installed such as via:\n"
                        "  sudo apt-get install python3-tk")
else:
    import tkMessageBox as messagebox  # noqa: F401  # type: ignore


def echo0(*args, **kwargs):
    kwargs['file'] = sys.stderr
    print(*args, **kwargs)


def shlex_quote(value):
    # type: (str) -> str
    """Mimic shlex_quote from six"""
    if platform.system() == "Windows":
        # For some reason shlex uses single quotes in Windows which fails with
        # "The filename, directory name, or volume label syntax is incorrect."
        # so instead add double quotes manually:
        if " " in value:
            return '"' + value + '"'
        else:
            return value
    if hasattr(shlex, 'quote'):
        # requires Python 3.3
        return shlex.quote(value)
    else:
        import pipes  # type: ignore
        return pipes.quote(value)


def get_cygwin_path(path):
    """Replace {letter}: with /cygdrive/{letter}

    This uses path required by cygwin programs such as cwRsync.

    To avoid:
    > The source and destination cannot both be remote.
    > rsync error: syntax or usage error (code 1) at main.c(1415) [Receiver=3.3.0]

    Args:
        path (_type_): _description_
    """
    if (len(path) > 1) and (path[1] == ":"):
        path = "/cygdrive/" + path[0].lower() + path[2:].replace("\\", "/")
    return path


if platform.system() == "Windows":
    HOME = os.environ['USERPROFILE']
else:
    HOME = os.environ['HOME']


class RSync:
    _TOTAL_SIZE_FLAG = 'total size is '
    RSYNC_ARCHIVE = None

    @classmethod
    def detect_archive(cls):
        _found_archive = None
        DOWNLOADS = os.path.join(HOME, "Downloads")
        for sub in sorted(os.listdir(DOWNLOADS)):
            if sub.lower().startswith("cwrsync_"):
                # such as "cwrsync_6.3.0_x64_free.zip"
                if _found_archive:
                    echo0('Warning: using newer {} not {}'
                          .format(sub, _found_archive))
                _found_archive = os.path.join(DOWNLOADS, sub)
        return _found_archive

    RSYNC_DIR = "C:\\PortableApps\\cwRsync"
    # TODO: ^ bin subfolder may need to be in PATH! See cwrsync.cmd for example
    # RSYNC_BIN = os.path.join(RSYNC_DIR, "cwrsync.cmd")  # only a template!
    RSYNC_BIN = os.path.join(RSYNC_DIR, "bin", "rsync.exe")

    def __init__(self):
        self.rsync_path = shutil.which("rsync")  # type: str|None
        # ^ `which` requires Python 3.3
        #   (Uses os.environ['PATH'], or falls back to os.defpath)
        if not self.rsync_path:
            if platform.system() == "Windows":
                if os.path.isfile(RSync.RSYNC_BIN):
                    self.rsync_path = RSync.RSYNC_BIN
                else:
                    RSync.RSYNC_ARCHIVE = RSync.detect_archive()
                    if not RSync.RSYNC_ARCHIVE:
                        raise RuntimeError(
                            "BackupGoNow RSync requires the rsync command"
                            " in the PATH or custom location {} containing"
                            " {}"
                            " (Set RSync.RSYNC_DIR before using RSync"
                            " constructor to change custom location)."
                            .format(RSync.RSYNC_DIR, RSync.RSYNC_BIN)
                        )

                    with zipfile.ZipFile(RSync.RSYNC_ARCHIVE, 'r') as zip_ref:
                        logger.warning(
                            "Extracting {} to {}..."
                            .format(RSync.RSYNC_ARCHIVE, RSync.RSYNC_DIR))
                        zip_ref.extractall(RSync.RSYNC_DIR)
                    logger.warning("Done extracting.")
                    if os.path.isfile(RSync.RSYNC_BIN):
                        self.rsync_path = RSync.RSYNC_BIN
                    else:
                        logger.error(
                            "Extracting didn't result in {}"
                            .format(RSync.RSYNC_BIN))
            else:
                raise RuntimeError(
                    "BackupGoNow RSync requires the rsync command in the PATH."
                )
        self._reset()

    def _reset(self):
        self.progress = 0.0  # The progress from 0.0 to 1.0
        self.totalSize = sys.float_info.max
        self.error_str = ""

    def changed(self, progress, message=None, error=None):
        echo0("Your program should overload this function."
              " It accepts a value from 0.0 to 1.0, and optionally,"
              " a message and an error:\n"
              "changed({}, message=\"{}\", error=\"{}\")"
              "".format(progress, message, error))

    def run(self, src, dst, exclude_from=None, include_from=None,
            exclude=None, include=None):
        '''Start and monitor a single rsync operation.
        Args:
            dst (str): This is the backup destination. The folder name of src
                (but not the full path) will be added under dst.

        Returns:
            int: 0 if good, otherwise error code (positive is for an
                error code returned by rsync, negative is for internal
                error).
        '''
        src = get_cygwin_path(src)
        dst = get_cygwin_path(dst)

        sep = "/"  # "/"" even on windows due to cwRsync requiring /cygdrive/!
        #   (See get_cygwin_path, which does not use os.path.sep (replaces all)

        cmd = (shlex_quote(self.rsync_path)
               + ' -asz --stats --dry-run ' + src + sep + ' ' + dst)
        # -s: --secluded-args "use the protocol to safely send the args"
        # ^ long arg is "--protect-args" in older versions, so always use -s!
        # ^ must add sep to src so rsync doesn't create extra sub-subfolder!
        echo0('Dry run ({}):'.format(cmd))
        my_env = os.environ.copy()
        RSYNC_BIN_DIR = os.path.dirname(self.rsync_path) # type: ignore
        if platform.system() == "Windows":
            my_env['CWRSYNCHOME'] = os.path.dirname(RSYNC_BIN_DIR)
            working_dir = my_env['CWRSYNCHOME']
            # ^ contains home/%USERNAME%/.ssh (See readme)
            # Based on the following lines from cwrsync's included cwrsync.cmd:
            # SET CWRSYNCHOME=%~dp0
            # REM Make cwRsync home as a part of system PATH to find required DLLs
            # SET PATH=%CWRSYNCHOME%\bin;%PATH%
            my_env["PATH"] = RSYNC_BIN_DIR + os.pathsep + my_env["PATH"]
        else:
            working_dir = RSYNC_BIN_DIR

        # FIXME: ^ Test self.rsync_path with spaces.
        # shell = platform.system() != "Windows"
        shell = True
        self._reset()
        # The dry run only prints statistics. Collect both streams before
        # deciding whether it is safe to start the transfer.
        with subprocess.Popen(
            cmd,
            cwd=working_dir,
            env=my_env,
            shell=shell,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as proc:
            stats, diagnostics = proc.communicate()
        self._report_diagnostics(diagnostics, proc.returncode)
        if proc.returncode:
            return proc.returncode

        match = re.search(rb'Number of files: ([\d,]+)', stats)
        total_files = int(match.group(1).replace(b',', b'')) if match else -1
        echo0('Number of files: ' + str(total_files))

        cmd = (shlex_quote(self.rsync_path)
               + ' -asvz  --progress ' + src + sep + ' ' + dst)
        # ^ must add sep to src so rsync doesn't create extra sub-subfolder!
        echo0('\n\n========\nLive run ({}):'.format(cmd))

        # A diagnostic isn't necessarily a failure. Keep stderr separate
        # without blocking progress while waiting for a line on either pipe.
        with tempfile.TemporaryFile() as stderr_file:
            with subprocess.Popen(
                cmd,
                shell=shell,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
            ) as proc:
                for line in proc.stdout:
                    self._read_progress(line.decode('utf-8', 'replace'),
                                        total_files)
            # Even to-check=0 can be followed by a transfer error.
            stderr_file.seek(0)
            self._report_diagnostics(stderr_file.read(), proc.returncode)
        return proc.returncode

    def _report_diagnostics(self, diagnostics, code):
        if not diagnostics:
            return
        message = diagnostics.decode('utf-8', 'replace')
        if code:
            self.error_str = message
            self.changed(None, error=message.strip())
        else:
            self.changed(None, message=message.strip())

    def _read_progress(self, output, total_files):
        if output.startswith('skipping non-regular file'):
            self.changed(None, message=output.strip())
            return
        sizeFlagI = output.find(RSync._TOTAL_SIZE_FLAG)
        if sizeFlagI >= 0:
            sizeStartI = sizeFlagI + len(RSync._TOTAL_SIZE_FLAG)
            sizeEndI = output.find(" ", sizeStartI)
            if sizeEndI >= 0:
                sizeStr = output[sizeStartI:sizeEndI].strip()
                sizeStr = sizeStr.replace(",", "")
                self.totalSize = float(int(sizeStr))
                echo0("self.totalSize: {}".format(self.totalSize))
        elif output.startswith("sent"):
            return
        elif 'to-check' in output or 'to-chk' in output:
            match = re.search(r'(?:to-check|to-chk)=(\d+)/(\d+)', output)
            if match and total_files > 0:
                remaining, count = map(int, match.groups())
                self.progress = (count - remaining) / total_files
                self.changed(self.progress)
        elif 'sending incremental file list' in output:
            self.progress = 0.0
        elif output.strip():
            print("unknown output: '''{}'''".format(output))
