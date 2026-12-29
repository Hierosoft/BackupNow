import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch


TEST_SUB_DIR = os.path.dirname(os.path.realpath(__file__))

TEST_DATA_DIR = os.path.join(TEST_SUB_DIR, "data")

if __name__ == "__main__":
    TESTS_DIR = os.path.dirname(TEST_SUB_DIR)
    REPO_DIR = os.path.dirname(TESTS_DIR)
    sys.path.insert(0, REPO_DIR)

from backupnow import (  # noqa: E402
    getRelPaths,
    echo0,
)

from backupnow.rsync import (  # noqa: E402
    RSync,
    get_cygwin_path,
)

from tests.backupnow.test_backupgonowcmd import (  # noqa: E402, E501
    TestBackupGoNowCmd,
)


class TestRSync(unittest.TestCase):
    src = os.path.join(TEST_DATA_DIR, "source1")

    def __init__(self, *args, **kwargs):
        # super(TestBackupGoNowCmd).__init__()
        unittest.TestCase.__init__(self, *args, **kwargs)
        # self.src = TestBackupGoNowCmd.src
        self.source1_subtree = TestBackupGoNowCmd.source1_subtree
        self.new_dst = os.path.join(TEST_DATA_DIR, "destination-new")
        self.existing_dst = os.path.join(TEST_DATA_DIR, "destination-exists")
        self.creatable_paths = (self.new_dst, self.existing_dst)

    def assertSameNames(self, src, dst):
        self.assertEqual(
            getRelPaths(src),
            getRelPaths(dst)
        )

    @classmethod
    def set_args(cls, src, dst):
        if len(sys.argv) < 2:
            sys.argv.append(src)
        else:
            sys.argv[1] = src
        if len(sys.argv) < 3:
            sys.argv.append(dst)
        else:
            sys.argv[2] = dst
        if len(sys.argv) > 3:
            del sys.argv[3:]
        echo0("Using args: {}".format(sys.argv[1:]))

    def changed(self, progress, message=None, error=None):
        msg = ""
        if progress:
            msg += "\r"+str(round(progress*100))+"%"
        if message:
            echo0("message=\"{}\"".format(message))
        if error:
            echo0("error=\"{}\"".format(error))
        echo0(msg)

    def test_get_cygwin_path(self):
        self.assertEqual(
            get_cygwin_path("C:\\PortableApps"),
            "/cygdrive/c/PortableApps",
        )
        self.assertEqual(
            get_cygwin_path("D:\\Videos\\Projects"),
            "/cygdrive/d/Videos/Projects",
        )

    def run_with_diagnostics(self, diagnostics, exit_code, output="",
                             fail_dry_run=False):
        # Exercise the pipes and process exit status without relying on
        # a particular filesystem to reject a file name.
        popen = subprocess.Popen

        def run_rsync(cmd, **kwargs):
            if fail_dry_run:
                self.assertIn('--dry-run', cmd)
            if '--dry-run' in cmd and not fail_dry_run:
                script = "print('Number of files: 1')"
            else:
                script = (
                    "import sys\n"
                    "sys.stdout.write({!r})\n"
                    "print('100% (xfr#1, to-check=0/1)')\n"
                    "sys.stderr.write({!r})\n"
                    "sys.exit({})\n"
                ).format(output, diagnostics, exit_code)
            kwargs['shell'] = False
            return popen([sys.executable, '-c', script], **kwargs)

        rsync = RSync()
        with patch.object(rsync, 'changed') as changed:
            with patch('backupnow.rsync.subprocess.Popen', run_rsync):
                code = rsync.run(self.src, self.new_dst)
        return code, changed

    def test_successful_transfer_with_warning(self):
        warning = 'skipping socket (creation unsupported here): demo.sock'
        code, changed = self.run_with_diagnostics(warning + '\n', 0)
        self.assertEqual(code, 0)
        changed.assert_any_call(1.0)
        changed.assert_any_call(None, message=warning)

    def test_skipped_file_on_stdout(self):
        warning = 'skipping non-regular file "Documents"'
        code, changed = self.run_with_diagnostics('', 0, output=warning + '\n')
        self.assertEqual(code, 0)
        changed.assert_any_call(None, message=warning)

    def test_partial_transfer_reports_rsync_error(self):
        error = 'rsync: mkstemp failed: Invalid argument (22)'
        code, changed = self.run_with_diagnostics(error + '\n', 23)
        self.assertEqual(code, 23)
        changed.assert_any_call(None, error=error)

    def test_dry_run_error_prevents_transfer(self):
        error = 'rsync: link_stat failed: No such file or directory (2)'
        code, changed = self.run_with_diagnostics(error, 23, fail_dry_run=True)
        self.assertEqual(code, 23)
        changed.assert_called_once_with(None, error=error)

    def test_final_progress_does_not_override_exit_code(self):
        code, _ = self.run_with_diagnostics('', 12)
        self.assertEqual(code, 12)

    def test_existing_destination(self):
        src = os.path.join(TEST_DATA_DIR, "source1")
        dst = self.existing_dst
        if os.path.isdir(dst):
            echo0("Removing old \"{}\"".format(dst))
            shutil.rmtree(dst)
        os.mkdir(dst)
        # self.set_args(src, dst)
        rsync = RSync()
        rsync.changed = self.changed
        code = rsync.run(src, dst)
        if code != 0:
            raise RuntimeError("rsync failed with code {}".format(code))
        self.assertSameNames(src, dst)

    def test_new_destination(self):
        src = self.src
        dst = os.path.join(TEST_DATA_DIR, "destination-new")
        if os.path.isdir(dst):
            echo0("Removing old \"{}\"".format(dst))
            shutil.rmtree(dst)
        # self.set_args(src, dst)
        rsync = RSync()
        rsync.changed = self.changed
        code = rsync.run(src, dst)
        if code != 0:
            raise RuntimeError("rsync failed with code {}".format(code))
        self.assertSameNames(src, dst)

    def tearDown(self):
        for dst in self.creatable_paths:
            if os.path.isdir(dst):
                shutil.rmtree(dst)


if __name__ == "__main__":
    unittest.main()

    # testcase = TestBackupGoNowCmd()
    # testcase.test_existing_destination()

    # src = os.path.join(TEST_DATA_DIR, "source1")
    # dst = os.path.join(TEST_DATA_DIR, "destination-exists")
    # if os.path.isdir(dst):
    #     echo0("Removing old \"{}\"".format(dst))
    #     shutil.rmtree(dst)
    # os.mkdir(dst)
    # self.set_args(src, dst)
    # rsync = RSync()

    # def changed(self, progress, message=None, error=None):
    #     msg = ""
    #     if progress:
    #         msg += "\r"+str(round(progress*100))+"%"
    #     if message:
    #         echo0("message=\"{}\"".format(message))
    #     if error:
    #         echo0("error=\"{}\"".format(error))
    #     echo0(msg)

    # rsync.changed = changed
    # code = rsync.run(src, dst)
